"""Ghi ``match_topk`` kèm điểm thành phần và evidence (SPEC §4B, §4E, §4F)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from screening_matching.matching.features import CvMatrix, JdMatrix, skill_list
from screening_matching.matching.scoring import COMPONENTS, ScoreParts
from screening_matching.repro.hashing import canonical_json, combine_keys, sha256_file

if TYPE_CHECKING:
    from screening_matching.matching.env import MatchEnv

# File mã nguồn quyết định điểm: đổi chúng thì match_key đổi (thay cho matcher_git_sha).
MATCHER_SOURCES: Final = ("features.py", "scoring.py", "topk.py")
_DIGITS: Final = 4


def matcher_digest(source_root: Path) -> str:
    """Hash mã nguồn bộ chấm.

    Args:
        source_root: Thư mục ``matching/``.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return combine_keys(*(sha256_file(source_root / name) for name in MATCHER_SOURCES))


def components_json(parts: ScoreParts, jds: JdMatrix, cell: tuple[int, int], ir_json: str) -> str:
    """Điểm thành phần và evidence của một cặp.

    Args:
        parts: Điểm.
        jds: Ma trận JD.
        cell: (hàng CV, cột JD).
        ir_json: Scoring IR của CV (lấy chuỗi kỹ năng gốc làm evidence).

    Returns:
        JSON chuẩn.
    """
    row, col = cell
    req = jds.requirements[jds.jd_ids[col]]
    ir = json.loads(ir_json)
    skills = set(ir.get("skills") or [])
    raw_by_id: dict[str, list[str]] = {}
    for item in ir.get("skills_raw") or []:
        if item.get("id"):
            raw_by_id.setdefault(item["id"], []).append(item["raw"])
    must, nice = skill_list(req, "must_have"), skill_list(req, "nice_to_have")
    matched = [s for s in must + nice if s in skills]
    return canonical_json(
        {
            "score": round(float(parts.score[row, col]), _DIGITS),
            "gate": round(float(parts.gate[row, col]), _DIGITS),
            **{
                name: round(float(parts.components[name][row, col]), _DIGITS) for name in COMPONENTS
            },
            "relevant_years": round(float(parts.relevant_years[row, col]), 1),
            "matched_must": [s for s in must if s in skills],
            "missing_must": [s for s in must if s not in skills],
            "matched_nice": [s for s in nice if s in skills],
            "evidence": {s: raw_by_id.get(s, [])[:2] for s in matched},
        }
    )


@dataclass(slots=True)
class TopkWriter:
    """Thay toàn bộ top-K của một JD.

    Attributes:
        conn: Kết nối ghi.
        env: Cấu hình và tài nguyên.
        ir_by_doc: ``doc_id`` → scoring IR (JSON) của các CV đã chấm.
    """

    conn: sqlite3.Connection
    env: MatchEnv
    ir_by_doc: dict[str, str]
    _matcher: str = field(init=False)
    _norm_keys: dict[str, str] = field(init=False, default_factory=dict)
    _jd_keys: dict[str, str] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        """Băm mã nguồn bộ chấm và đọc ``norm_key`` của các CV."""
        self._matcher = matcher_digest(self.env.source_root)
        self._norm_keys = {
            row[0]: row[1]
            for row in self.conn.execute(
                "SELECT doc_id, norm_key FROM ir_scoring"
                " WHERE doc_id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(self.ir_by_doc)),),
            )
        }

    def replace_jd(
        self, jds: JdMatrix, col: int, cvs: CvMatrix, parts: ScoreParts, rows: list[int]
    ) -> list[str]:
        """Xóa top-K cũ của JD rồi ghi các hàng mới.

        Args:
            jds: Ma trận JD.
            col: Cột của JD.
            cvs: Ma trận CV.
            parts: Điểm.
            rows: Hàng CV theo hạng.

        Returns:
            Mã CV đã ghi.
        """
        self.conn.execute("DELETE FROM match_topk WHERE jd_id = ?", (jds.jd_ids[col],))
        for row in rows:
            self.insert(jds, col, cvs, parts, row)
        return [cvs.doc_ids[row] for row in rows]

    def insert(self, jds: JdMatrix, col: int, cvs: CvMatrix, parts: ScoreParts, row: int) -> None:
        """Ghi (hoặc thay) một cặp (CV, JD).

        Args:
            jds: Ma trận JD.
            col: Cột của JD.
            cvs: Ma trận CV.
            parts: Điểm.
            row: Hàng của CV.
        """
        jd_id, doc_id = jds.jd_ids[col], cvs.doc_ids[row]
        jd_key = self._jd_keys.get(jd_id)
        if jd_key is None:
            jd_key = self.conn.execute(
                "SELECT jd_key FROM jd_requirements WHERE jd_id = ?", (jd_id,)
            ).fetchone()[0]
            self._jd_keys[jd_id] = jd_key
        weights = self.env.config.weights.sha256
        key = combine_keys(self._norm_keys.get(doc_id, ""), jd_key, weights, self._matcher)
        self.conn.execute("DELETE FROM match_topk WHERE jd_id = ? AND cv_id = ?", (jd_id, doc_id))
        self.conn.execute(
            "INSERT INTO match_topk (jd_id, cv_id, score, components_json, match_key,"
            " computed_at) VALUES (?,?,?,?,?,?)",
            (
                jd_id,
                doc_id,
                round(float(parts.score[row, col]), _DIGITS),
                components_json(parts, jds, (row, col), self.ir_by_doc[doc_id]),
                key,
                datetime.now(tz=UTC).replace(microsecond=0).isoformat(),
            ),
        )

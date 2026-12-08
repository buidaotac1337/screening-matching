"""N–1: khi IR của một CV sẵn sàng, chấm với mọi JD đang mở và cập nhật top-K (SPEC §2.2, §4E)."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import load_ir_rows, score_cv_against_jds
from screening_matching.matching.topk import TopkWriter


@dataclass(frozen=True, slots=True)
class JobMatch:
    """Điểm của một CV với một JD.

    Attributes:
        jd_id: Mã JD.
        score: Điểm.
        entered_topk: CV vừa được ghi vào top-K của JD.
    """

    jd_id: str
    score: float
    entered_topk: bool


def match_cv(
    conn: sqlite3.Connection, env: MatchEnv, doc_id: str, *, write: bool
) -> list[JobMatch]:
    """Chấm một CV với mọi JD đang mở; tùy chọn chèn vào top-K của JD nếu đủ điểm.

    Args:
        conn: Kết nối (ghi nếu ``write``).
        env: Tài nguyên matching.
        doc_id: Mã CV (phải có IR).
        write: Cập nhật ``match_topk`` (luồng N–1) hay chỉ trả điểm (API ``/cvs/{id}/jobs``).

    Returns:
        Điểm theo JD, cao nhất trước.
    """
    requirements = load_open_jds(conn)
    cvs, jds, parts = score_cv_against_jds(conn, env, doc_id, requirements)
    if not cvs.doc_ids:
        return []
    store_k = env.config.funnel.store_k
    writer = TopkWriter(conn, env, dict(load_ir_rows(conn, None, [doc_id]))) if write else None
    results: list[JobMatch] = []
    for col, jd_id in enumerate(jds.jd_ids):
        score = float(parts.score[0, col])
        entered = False
        if writer is not None and _beats_kth(conn, jd_id, score, store_k):
            writer.insert(jds, col, cvs, parts, 0)
            _trim(conn, jd_id, store_k)
            entered = True
        results.append(JobMatch(jd_id, round(score, 4), entered))
    if write:
        conn.commit()
    return sorted(results, key=lambda item: (-item.score, item.jd_id))


def _beats_kth(conn: sqlite3.Connection, jd_id: str, score: float, store_k: int) -> bool:
    """CV có lọt top-K hiện tại của JD không (còn chỗ, hoặc hơn điểm thứ K)."""
    row = conn.execute(
        "SELECT COUNT(*), MIN(score) FROM (SELECT score FROM match_topk WHERE jd_id = ?"
        " ORDER BY score DESC LIMIT ?)",
        (jd_id, store_k),
    ).fetchone()
    return int(row[0]) < store_k or score > float(row[1])


def _trim(conn: sqlite3.Connection, jd_id: str, store_k: int) -> None:
    """Bỏ các dòng vượt quá K của JD."""
    conn.execute(
        "DELETE FROM match_topk WHERE jd_id = ? AND cv_id IN (SELECT cv_id FROM match_topk"
        " WHERE jd_id = ? ORDER BY score DESC, cv_id LIMIT -1 OFFSET ?)",
        (jd_id, jd_id, store_k),
    )

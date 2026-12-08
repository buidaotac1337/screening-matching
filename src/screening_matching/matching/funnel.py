"""Phễu 1–N: T0 → T1 → T2 → ``match_topk``, và hàng đợi trích xuất lazy (SPEC §2.1, §2.3)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from screening_matching.matching.config import MatchingConfig
from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import (
    CvMatrix,
    JdMatrix,
    build_cv_matrix,
    build_jd_matrix,
    skill_list,
)
from screening_matching.matching.fts import build_query, t1_search, window_start_rowid
from screening_matching.matching.scoring import ScoreParts, score_matrix, top_k
from screening_matching.matching.topk import TopkWriter
from screening_matching.typed_mapping import Mapping


@dataclass(slots=True)
class JdReport:
    """Kết quả phễu cho một JD.

    Attributes:
        jd_id: Mã JD.
        t1_hits: Mã CV T1 trả về theo hạng BM25.
        pending: CV chưa có IR được đưa vào hàng đợi lazy.
        scored: Số CV được chấm T2.
        stored: Mã CV đã ghi vào ``match_topk`` theo hạng.
    """

    jd_id: str
    t1_hits: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    scored: int = 0
    stored: list[str] = field(default_factory=list)


def window_since(config: MatchingConfig) -> str:
    """Mốc đầu cửa sổ T0 (ISO-8601 UTC).

    Args:
        config: Cấu hình matching.

    Returns:
        Ví dụ ``2024-12-01T00:00:00Z``.
    """
    as_of = config.funnel.as_of
    months = as_of.year * 12 + as_of.month - 1 - config.funnel.window_months
    start = datetime(months // 12, months % 12 + 1, 1, tzinfo=as_of.tzinfo)
    return start.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_ir_rows(
    conn: sqlite3.Connection, since: str | None, doc_ids: list[str] | None = None
) -> list[tuple[str, str]]:
    """Các dòng ``(doc_id, ir_json)`` của CV đã có IR, trong cửa sổ hoặc theo danh sách.

    Args:
        conn: Kết nối.
        since: Mốc đầu cửa sổ T0, ``None`` = cả kho.
        doc_ids: Chỉ lấy các CV này (``None`` = mọi CV).

    Returns:
        Dòng theo thứ tự ``doc_id``.
    """
    rows = conn.execute(
        "SELECT i.doc_id, i.ir_json FROM ir_scoring i JOIN documents d USING (doc_id)"
        " WHERE d.kind = 'cv' AND d.submitted_at >= ?"
        " AND (? IS NULL OR i.doc_id IN (SELECT value FROM json_each(?))) ORDER BY i.doc_id",
        (since or "", None if doc_ids is None else 1, json.dumps(doc_ids or [])),
    )
    return [(row[0], row[1]) for row in rows]


def run_funnel(
    conn: sqlite3.Connection,
    env: MatchEnv,
    requirements: dict[str, Mapping],
    *,
    include_archive: bool = False,
) -> list[JdReport]:
    """Chạy phễu cho các JD, ghi top-K và hàng đợi lazy.

    Args:
        conn: Kết nối ghi.
        env: Cấu hình và tài nguyên.
        requirements: Mã JD → yêu cầu.
        include_archive: Bỏ cửa sổ T0 (tìm cả kho cũ).

    Returns:
        Báo cáo theo JD.
    """
    funnel = env.config.funnel
    since = None if include_archive else window_since(env.config)
    min_rowid = window_start_rowid(conn, since)
    reports = {jd_id: JdReport(jd_id) for jd_id in sorted(requirements)}
    for jd_id, report in reports.items():
        req = requirements[jd_id]
        skills = jd_skills(req)
        report.t1_hits = t1_search(
            conn, build_query(skills, env.taxonomy, env.symbols), min_rowid, funnel.t1_top_k
        )
    extracted = {row[0] for row in conn.execute("SELECT doc_id FROM ir_scoring")}
    for report in reports.values():
        report.pending = [d for d in report.t1_hits if d not in extracted][: funnel.lazy_cap_per_jd]
    enqueue_lazy(conn, reports.values())
    vocab = env.vocabulary()
    jds = build_jd_matrix(requirements, vocab)
    if funnel.t2_scope == "window":
        rows = load_ir_rows(conn, since)
    else:
        union = sorted({d for r in reports.values() for d in r.t1_hits if d in extracted})
        rows = load_ir_rows(conn, since, union)
    cvs = build_cv_matrix(rows, vocab)
    parts = score_matrix(cvs, jds, env.config.weights)
    scores = _mask_to_t1(parts.score, cvs, jds, reports) if funnel.t2_scope == "t1" else parts.score
    writer = TopkWriter(conn, env, dict(rows))
    for col, ranked in enumerate(top_k(scores, funnel.store_k)):
        report = reports[jds.jd_ids[col]]
        report.scored = int(np.count_nonzero(scores[:, col] >= 0))
        kept = [row for row in ranked if scores[row, col] >= 0]
        report.stored = writer.replace_jd(jds, col, cvs, parts, kept)
    conn.commit()
    return list(reports.values())


def score_cv_against_jds(
    conn: sqlite3.Connection, env: MatchEnv, doc_id: str, requirements: dict[str, Mapping]
) -> tuple[CvMatrix, JdMatrix, ScoreParts]:
    """Chấm một CV với các JD (N–1), không ghi gì.

    Args:
        conn: Kết nối.
        env: Cấu hình và tài nguyên.
        doc_id: Mã CV.
        requirements: Mã JD → yêu cầu.

    Returns:
        Ma trận CV (1 hàng), ma trận JD và điểm.
    """
    vocab = env.vocabulary()
    jds = build_jd_matrix(requirements, vocab)
    cvs = build_cv_matrix(load_ir_rows(conn, None, [doc_id]), vocab)
    return cvs, jds, score_matrix(cvs, jds, env.config.weights)


def jd_skills(req: Mapping) -> list[str]:
    """Must-have rồi nice-to-have của một JD.

    Args:
        req: Yêu cầu JD.

    Returns:
        Mã kỹ năng.
    """
    return skill_list(req, "must_have") + skill_list(req, "nice_to_have")


def enqueue_lazy(conn: sqlite3.Connection, reports: Iterable[JdReport]) -> None:
    """Thêm CV chưa có IR vào hàng đợi lazy; CV đã có trong hàng đợi giữ ưu tiên tốt nhất.

    Args:
        conn: Kết nối ghi.
        reports: Báo cáo phễu theo JD.
    """
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for report in reports:
        for rank, doc_id in enumerate(report.pending):
            conn.execute(
                "INSERT INTO lazy_queue (doc_id, priority, requested_by, enqueued_at)"
                " VALUES (?,?,?,?) ON CONFLICT (doc_id) DO UPDATE SET"
                " priority = MIN(priority, excluded.priority)",
                (doc_id, rank, report.jd_id, now),
            )


def _mask_to_t1(
    scores: np.ndarray, cvs: CvMatrix, jds: JdMatrix, reports: dict[str, JdReport]
) -> np.ndarray:
    """Đặt điểm -1 cho CV không nằm trong top T1 của JD (chế độ ``t2_scope = t1``)."""
    masked = np.full_like(scores, -1.0)
    row_of = {doc_id: row for row, doc_id in enumerate(cvs.doc_ids)}
    for col, jd_id in enumerate(jds.jd_ids):
        rows = [row_of[d] for d in reports[jd_id].t1_hits if d in row_of]
        masked[rows, col] = scores[rows, col]
    return masked

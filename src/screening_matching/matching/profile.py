"""Hồ sơ phễu của một JD cho màn "JD → ứng viên" (SPEC §4L): số lượng và thời gian mỗi tầng.

Chỉ đọc: chạy lại T0/T1/T2 cho riêng JD đó để đo, không ghi ``match_topk`` hay hàng lazy.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable

from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import build_cv_matrix, build_jd_matrix
from screening_matching.matching.fts import build_query, t1_search, window_start_rowid
from screening_matching.matching.funnel import jd_skills, load_ir_rows, window_since
from screening_matching.matching.scoring import score_matrix
from screening_matching.typed_mapping import Mapping


def _timed[T](action: Callable[[], T]) -> tuple[T, float]:
    """Kết quả và thời gian (ms) của một hàm không tham số."""
    started = time.perf_counter()
    result = action()
    return result, round((time.perf_counter() - started) * 1000.0, 2)


def funnel_profile(
    conn: sqlite3.Connection, env: MatchEnv, jd_id: str, requirement: Mapping
) -> dict[str, object]:
    """Số CV và ms ở từng tầng T0 → T1 → T2 → T3 cho một JD.

    Args:
        conn: Kết nối (chỉ đọc).
        env: Tài nguyên matching.
        jd_id: Mã JD.
        requirement: Yêu cầu của JD.

    Returns:
        Danh sách tầng và hàng lazy của JD.
    """
    funnel = env.config.funnel
    since = window_since(env.config)
    min_rowid, t0_ms = _timed(lambda: window_start_rowid(conn, since))
    window = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE kind = 'cv' AND submitted_at >= ?", (since,)
    ).fetchone()[0]
    query = build_query(jd_skills(requirement), env.taxonomy, env.symbols)
    hits, t1_ms = _timed(lambda: t1_search(conn, query, min_rowid, funnel.t1_top_k))
    rows, load_ms = _timed(lambda: load_ir_rows(conn, since, hits))
    vocab = env.vocabulary()

    def score() -> int:
        jds = build_jd_matrix({jd_id: requirement}, vocab)
        parts = score_matrix(build_cv_matrix(rows, vocab), jds, env.config.weights)
        return int((parts.score[:, 0] >= 0).sum())

    scored, t2_ms = _timed(score)
    stored = conn.execute("SELECT COUNT(*) FROM match_topk WHERE jd_id = ?", (jd_id,)).fetchone()
    lazy = dict(
        conn.execute(
            "SELECT status, COUNT(*) FROM lazy_queue WHERE requested_by = ? GROUP BY status",
            (jd_id,),
        ).fetchall()
    )
    return {
        "jd_id": jd_id,
        "tiers": [
            {"tier": "T0", "label": "cửa sổ thời gian", "count": window, "ms": t0_ms},
            {"tier": "T1", "label": "FTS5 BM25", "count": len(hits), "ms": t1_ms},
            {
                "tier": "T2",
                "label": "heuristic (CV đã có IR)",
                "count": scored,
                "ms": t2_ms + load_ms,
            },
            {
                "tier": "T3",
                "label": f"top-K lưu sẵn (K = {funnel.store_k})",
                "count": stored[0],
                "ms": None,
            },
        ],
        "lazy": lazy,
        "lazy_cap": funnel.lazy_cap_per_jd,
    }

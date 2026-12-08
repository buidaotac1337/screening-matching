"""Một đợt M–N: đọc đồ thị thưa từ ``match_topk``, giải và ghi ``assignments`` (SPEC §2.2)."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from screening_matching.matching.assign import (
    Problem,
    Solution,
    solve_cp_sat,
    solve_lsa,
    solve_min_cost_flow,
)
from screening_matching.matching.config import AssignmentConfig

SOLVERS = ("min_cost_flow", "lsa", "cp_sat")


def load_problem(
    conn: sqlite3.Connection, config: AssignmentConfig, jd_ids: list[str] | None = None
) -> Problem:
    """Dựng bài toán từ top-K của các JD đang mở.

    Args:
        conn: Kết nối.
        config: Tham số M–N.
        jd_ids: Chỉ các JD này (``None`` = mọi JD đang mở).

    Returns:
        Bài toán.
    """
    rows = conn.execute(
        "SELECT m.cv_id, m.jd_id, m.score, j.cap FROM match_topk m"
        " JOIN jd_requirements j USING (jd_id) WHERE j.status = 'open' AND m.score >= ?"
        " AND (? IS NULL OR m.jd_id IN (SELECT value FROM json_each(?)))"
        " ORDER BY m.jd_id, m.cv_id",
        (config.min_score, None if jd_ids is None else 1, json.dumps(jd_ids or [])),
    ).fetchall()
    cvs = sorted({row[0] for row in rows})
    jds = sorted({row[1] for row in rows})
    cv_index = {cv: i for i, cv in enumerate(cvs)}
    jd_index = {jd: i for i, jd in enumerate(jds)}
    caps = dict.fromkeys(range(len(jds)), 0)
    for row in rows:
        caps[jd_index[row[1]]] = config.cap_override or int(row[3])
    return Problem(
        cvs=cvs,
        jds=jds,
        edges=[(cv_index[row[0]], jd_index[row[1]], float(row[2])) for row in rows],
        caps=[caps[i] for i in range(len(jds))],
        max_jobs_per_cv=config.max_jobs_per_cv,
    )


def solve(problem: Problem, config: AssignmentConfig, solver: str) -> Solution:
    """Giải bằng solver được chọn.

    Args:
        problem: Bài toán.
        config: Tham số M–N.
        solver: ``min_cost_flow``, ``lsa`` hoặc ``cp_sat``.

    Returns:
        Lời giải.

    Raises:
        ValueError: Nếu tên solver không hợp lệ.
    """
    if solver == "min_cost_flow":
        return solve_min_cost_flow(problem, config.score_scale)
    if solver == "lsa":
        return solve_lsa(problem)
    if solver == "cp_sat":
        return solve_cp_sat(problem, config.score_scale, config.cp_sat_time_limit_s)
    msg = f"solver không hợp lệ: {solver} (chọn một trong {SOLVERS})"
    raise ValueError(msg)


def run_batch(
    conn: sqlite3.Connection,
    config: AssignmentConfig,
    solver: str = "min_cost_flow",
    jd_ids: list[str] | None = None,
) -> tuple[str, Solution]:
    """Giải một đợt M–N và ghi kết quả.

    Args:
        conn: Kết nối ghi.
        config: Tham số M–N.
        solver: Tên solver.
        jd_ids: Chỉ các JD này.

    Returns:
        (``batch_id``, lời giải).
    """
    problem = load_problem(conn, config, jd_ids)
    solution = solve(problem, config, solver)
    now = datetime.now(tz=UTC).replace(microsecond=0)
    batch_id = f"mn-{now:%Y%m%dT%H%M%SZ}-{solver}-{len(solution.pairs)}"
    with conn:
        conn.executemany(
            "INSERT INTO assignments (batch_id, cv_id, jd_id, score, solver, objective, gap,"
            " created_at) VALUES (?,?,?,?,?,?,?,?)",
            [
                (
                    batch_id,
                    problem.cvs[cv],
                    problem.jds[jd],
                    score,
                    solver,
                    solution.objective,
                    solution.gap,
                    now.isoformat(),
                )
                for cv, jd, score in solution.pairs
            ],
        )
    return batch_id, solution

"""Benchmark M–N (SPEC §5.5): thời gian giải theo lưới và đối chiếu tổng điểm giữa các solver.

Đồ thị dựng từ điểm heuristic thật trên IR lớp S (cả kho): mỗi JD lấy top-N ứng viên. JD được
lặp lại (``jd-0001#2``...) khi lưới cần nhiều JD hơn số JD đang mở. LSA chỉ chạy khi ma trận dày
đủ nhỏ; CP-SAT chạy với giới hạn thời gian trong ``matching.toml``.
"""

from __future__ import annotations

import argparse
import itertools
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Final

from benchmarks.capacity.results_io import write_json
from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.matching.assign import (
    Problem,
    Solution,
    solve_cp_sat,
    solve_lsa,
    solve_min_cost_flow,
)
from screening_matching.matching.env import load_env
from screening_matching.matching.features import build_cv_matrix, build_jd_matrix, load_open_jds
from screening_matching.matching.funnel import load_ir_rows
from screening_matching.matching.scoring import score_matrix, top_k
from screening_matching.repro.environment import probe_host
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
JD_COUNTS: Final = (10, 30, 50)
CANDIDATES: Final = (500, 1000, 2000)
CAPS: Final = (1, 5, 20)
# Ô của ma trận dày tối đa cho LSA (float64): ~1,6 GB.
LSA_MAX_CELLS: Final = 200_000_000


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--no-cp-sat", action="store_true", help="Bỏ CP-SAT (chạy nhanh)")
    args = parser.parse_args()
    repo = find_repo_root()
    env = load_env(repo)
    conn = connect(repo.root / args.db, read_only=True)
    try:
        requirements = load_open_jds(conn)
        rows = [r for r in load_ir_rows(conn, None) if r[0].startswith(("cv-s-", "cv-h-"))]
    finally:
        conn.close()
    vocab = env.vocabulary()
    jds = build_jd_matrix(requirements, vocab)
    cvs = build_cv_matrix(rows, vocab)
    scores = score_matrix(cvs, jds, env.config.weights).score
    ranked = top_k(scores, max(CANDIDATES))
    columns = [
        [(row, float(scores[row, col])) for row in ranked[col]] for col in range(len(jds.jd_ids))
    ]
    settings = env.config.assignment
    results: list[dict[str, object]] = []
    for n_jd, n_cand, cap in itertools.product(JD_COUNTS, CANDIDATES, CAPS):
        problem = make_problem(columns, (n_jd, n_cand, cap), settings.max_jobs_per_cv)
        solutions = [solve_min_cost_flow(problem, settings.score_scale)]
        cells = len(problem.cvs) * sum(problem.caps)
        if cells <= LSA_MAX_CELLS:
            solutions.append(solve_lsa(problem))
        if not args.no_cp_sat:
            solutions.append(
                solve_cp_sat(problem, settings.score_scale, settings.cp_sat_time_limit_s)
            )
        results.append(report(problem, (n_jd, n_cand, cap), solutions))
        LOGGER.info("%s", results[-1]["summary"])
        write_json(
            repo.results / "matching" / "assignment.json",
            {"host": asdict(probe_host()), "settings": asdict(settings), "grid": results},
        )


def make_problem(
    columns: list[list[tuple[int, float]]], size: tuple[int, int, int], max_jobs: int
) -> Problem:
    """Bài toán với ``n_jd`` JD, ``n_cand`` ứng viên mỗi JD và sức chứa ``cap``.

    Args:
        columns: Theo JD: (hàng CV, điểm) đã xếp hạng.
        size: (số JD, số ứng viên mỗi JD, sức chứa).
        max_jobs: Số vị trí tối đa mỗi ứng viên.

    Returns:
        Bài toán.
    """
    n_jd, n_cand, cap = size
    edges_raw = [
        (row, jd, score)
        for jd in range(n_jd)
        for row, score in columns[jd % len(columns)][:n_cand]
        if score > 0
    ]
    rows = sorted({row for row, _, _ in edges_raw})
    index = {row: i for i, row in enumerate(rows)}
    return Problem(
        cvs=[str(row) for row in rows],
        jds=[f"jd{jd}" for jd in range(n_jd)],
        edges=[(index[row], jd, score) for row, jd, score in edges_raw],
        caps=[cap] * n_jd,
        max_jobs_per_cv=max_jobs,
    )


def report(
    problem: Problem, size: tuple[int, int, int], solutions: list[Solution]
) -> dict[str, object]:
    """Kết quả một ô của lưới, kèm chênh lệch tổng điểm so với min-cost flow.

    Args:
        problem: Bài toán.
        size: (số JD, số ứng viên mỗi JD, sức chứa).
        solutions: Lời giải các solver (min-cost flow đứng đầu).

    Returns:
        Bản ghi kết quả.
    """
    reference = solutions[0].objective
    rows = [
        {
            "solver": s.solver,
            "objective": s.objective,
            "assigned": len(s.pairs),
            "wall_ms": round(s.wall_ms, 1),
            "optimal": s.optimal,
            "gap": None if s.gap is None else round(s.gap, 6),
            "diff_vs_mcf": round(s.objective - reference, 6),
        }
        for s in solutions
    ]
    n_jd, n_cand, cap = size
    summary = f"JD={n_jd} cand={n_cand} cap={cap} " + " ".join(
        f"{r['solver']}={r['wall_ms']}ms" for r in rows
    )
    return {
        "jds": n_jd,
        "candidates_per_jd": n_cand,
        "cap": cap,
        "cvs": len(problem.cvs),
        "edges": len(problem.edges),
        "solvers": rows,
        "summary": summary,
    }


if __name__ == "__main__":
    main()

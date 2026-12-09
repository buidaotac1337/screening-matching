"""Kiểm tra ràng buộc ``min_per_jd`` của đợt M–N: chọn solver, kẹp mức tối thiểu, ghi kết quả."""

from __future__ import annotations

import sqlite3
from dataclasses import replace

import pytest

from screening_matching.matching.batch import check_solver, default_solver, load_problem, run_batch
from screening_matching.matching.config import AssignmentConfig

BASE = AssignmentConfig(
    max_jobs_per_cv=1, min_score=0.0, score_scale=1000, cp_sat_time_limit_s=10.0
)


def _db() -> sqlite3.Connection:
    """DB nhỏ: JD ``a`` (cap 3) có 4 ứng viên, JD ``b`` (cap 3) chỉ có 1, mọi CV thích ``a`` hơn."""
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE jd_requirements (jd_id TEXT, cap INTEGER, status TEXT);"
        "CREATE TABLE match_topk (cv_id TEXT, jd_id TEXT, score REAL);"
        "CREATE TABLE assignments (batch_id TEXT, cv_id TEXT, jd_id TEXT, score REAL,"
        " solver TEXT, objective REAL, gap REAL, created_at TEXT);"
        "INSERT INTO jd_requirements VALUES ('a', 3, 'open'), ('b', 3, 'open');"
        "INSERT INTO match_topk VALUES ('c1','a',.9),('c2','a',.8),('c3','a',.7),('c4','a',.6),"
        " ('c1','b',.05);"
    )
    return conn


def test_default_solver_switches_to_cp_sat_when_minimum_set() -> None:
    """Không có mức tối thiểu thì min-cost flow; có thì CP-SAT."""
    assert default_solver(BASE) == "min_cost_flow"
    assert default_solver(replace(BASE, min_per_jd=1)) == "cp_sat"


def test_check_solver_rejects_exact_solvers_with_minimum() -> None:
    """Min-cost flow và LSA không giải được mức tối thiểu, nên bị từ chối thay vì bỏ qua nó."""
    config = replace(BASE, min_per_jd=1)
    check_solver(config, "cp_sat")
    for solver in ("min_cost_flow", "lsa", "nope"):
        with pytest.raises(ValueError, match=solver):
            check_solver(config, solver)


def test_load_problem_caps_minimum_by_capacity_and_candidates() -> None:
    """Mức tối thiểu bị kẹp theo cap và theo số ứng viên có cạnh tới JD."""
    problem = load_problem(_db(), replace(BASE, min_per_jd=5))
    assert problem.min_per_jd == {0: 3, 1: 1}
    assert load_problem(_db(), BASE).min_per_jd == {}


def test_run_batch_meets_minimum_at_a_score_cost() -> None:
    """Có ràng buộc thì JD ``b`` nhận người dù tổng điểm thấp hơn lời giải không ràng buộc."""
    conn = _db()
    _, free = run_batch(conn, BASE)
    batch_id, bound = run_batch(conn, replace(BASE, min_per_jd=1))
    assert {jd for _, jd, _ in free.pairs} == {0}
    assert {jd for _, jd, _ in bound.pairs} == {0, 1}
    assert bound.objective < free.objective
    assert "cp_sat" in batch_id
    solvers = {row[0] for row in conn.execute("SELECT DISTINCT solver FROM assignments")}
    assert solvers == {"min_cost_flow", "cp_sat"}

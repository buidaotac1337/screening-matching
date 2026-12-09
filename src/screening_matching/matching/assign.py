"""Phân bổ M–N: tối đa tổng điểm với sức chứa JD và số vị trí mỗi ứng viên (SPEC §4E).

Ba solver trên cùng một bài toán: OR-Tools ``SimpleMinCostFlow`` (chính), SciPy
``linear_sum_assignment`` (kiểm chứng, chỉ khi mỗi ứng viên nhận ≤ 1 vị trí) và CP-SAT (khi có
ràng buộc phụ, có giới hạn thời gian và báo gap so với cận trên).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
from ortools.graph.python import min_cost_flow
from ortools.sat.python import cp_model
from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True, slots=True)
class Problem:
    """Bài toán phân bổ trên đồ thị thưa.

    Attributes:
        cvs: Mã ứng viên theo chỉ số.
        jds: Mã JD theo chỉ số.
        edges: Các cạnh (chỉ số CV, chỉ số JD, điểm).
        caps: Sức chứa ``cap_j`` của từng JD.
        max_jobs_per_cv: Số vị trí tối đa mỗi ứng viên.
        min_per_jd: Ràng buộc phụ: số người tối thiểu mỗi JD (chỉ CP-SAT dùng).
    """

    cvs: list[str]
    jds: list[str]
    edges: list[tuple[int, int, float]]
    caps: list[int]
    max_jobs_per_cv: int
    min_per_jd: dict[int, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Solution:
    """Kết quả một solver.

    Attributes:
        solver: Tên solver.
        pairs: Cặp (chỉ số CV, chỉ số JD, điểm) được chọn.
        objective: Tổng điểm.
        wall_ms: Thời gian giải.
        optimal: Solver chứng minh được tối ưu.
        gap: Khoảng cách tương đối tới cận trên (``None`` với solver chính xác).
    """

    solver: str
    pairs: list[tuple[int, int, float]]
    objective: float
    wall_ms: float
    optimal: bool
    gap: float | None


def solve_min_cost_flow(problem: Problem, scale: int) -> Solution:
    """Min-cost flow: nguồn → CV → JD → đích, cộng cạnh nguồn → đích chi phí 0 để không ép gán.

    Args:
        problem: Bài toán.
        scale: Hệ số đổi điểm sang số nguyên.

    Returns:
        Lời giải tối ưu (với điểm đã làm tròn theo ``scale``).

    Raises:
        RuntimeError: Nếu solver không tìm được lời giải.
    """
    started = time.perf_counter()
    n_cv, n_jd = len(problem.cvs), len(problem.jds)
    source, sink = n_cv + n_jd, n_cv + n_jd + 1
    supply = min(sum(problem.caps), n_cv * problem.max_jobs_per_cv)
    flow = min_cost_flow.SimpleMinCostFlow()
    for cv in range(n_cv):
        flow.add_arc_with_capacity_and_unit_cost(source, cv, problem.max_jobs_per_cv, 0)
    first_edge = flow.num_arcs()
    for cv, jd, score in problem.edges:
        flow.add_arc_with_capacity_and_unit_cost(cv, n_cv + jd, 1, -round(score * scale))
    for jd, cap in enumerate(problem.caps):
        flow.add_arc_with_capacity_and_unit_cost(n_cv + jd, sink, cap, 0)
    flow.add_arc_with_capacity_and_unit_cost(source, sink, supply, 0)
    flow.set_node_supply(source, supply)
    flow.set_node_supply(sink, -supply)
    if flow.solve() != flow.OPTIMAL:
        msg = "min-cost flow không có lời giải tối ưu"
        raise RuntimeError(msg)
    pairs = [
        edge for offset, edge in enumerate(problem.edges) if flow.flow(first_edge + offset) > 0
    ]
    return _solution("min_cost_flow", pairs, started, optimal=True, gap=None)


def solve_lsa(problem: Problem) -> Solution:
    """Kiểm chứng bằng ``linear_sum_assignment``: nhân mỗi JD thành ``cap_j`` cột.

    Args:
        problem: Bài toán (``max_jobs_per_cv`` phải bằng 1).

    Returns:
        Lời giải tối ưu.

    Raises:
        ValueError: Nếu ứng viên được nhận nhiều hơn một vị trí.
    """
    if problem.max_jobs_per_cv != 1:
        msg = "LSA chỉ kiểm chứng được khi max_jobs_per_cv = 1"
        raise ValueError(msg)
    started = time.perf_counter()
    columns = [jd for jd, cap in enumerate(problem.caps) for _ in range(cap)]
    first_col = np.cumsum([0, *problem.caps[:-1]])
    weights = np.zeros((len(problem.cvs), len(columns)), dtype=np.float64)
    for cv, jd, score in problem.edges:
        weights[cv, first_col[jd] : first_col[jd] + problem.caps[jd]] = score
    rows, cols = linear_sum_assignment(weights, maximize=True)
    by_pair = {(cv, jd): score for cv, jd, score in problem.edges}
    pairs = [
        (int(r), columns[c], by_pair[(int(r), columns[c])])
        for r, c in zip(rows, cols, strict=True)
        if weights[r, c] > 0
    ]
    return _solution("lsa", pairs, started, optimal=True, gap=None)


def solve_cp_sat(problem: Problem, scale: int, time_limit_s: float, workers: int = 8) -> Solution:
    """CP-SAT với ràng buộc phụ ``min_per_jd``; báo gap so với cận trên của solver.

    Args:
        problem: Bài toán.
        scale: Hệ số đổi điểm sang số nguyên.
        time_limit_s: Giới hạn thời gian.
        workers: Số luồng tìm kiếm.

    Returns:
        Lời giải tốt nhất tìm được.

    Raises:
        RuntimeError: Nếu không tìm được lời giải khả thi.
    """
    started = time.perf_counter()
    model = cp_model.CpModel()
    chosen = [model.new_bool_var(f"x{i}") for i in range(len(problem.edges))]
    by_cv: dict[int, list[cp_model.IntVar]] = {}
    by_jd: dict[int, list[cp_model.IntVar]] = {}
    for var, (cv, jd, _) in zip(chosen, problem.edges, strict=True):
        by_cv.setdefault(cv, []).append(var)
        by_jd.setdefault(jd, []).append(var)
    for items in by_cv.values():
        model.add(sum(items) <= problem.max_jobs_per_cv)
    for jd, items in by_jd.items():
        model.add(sum(items) <= problem.caps[jd])
        if jd in problem.min_per_jd:
            model.add(sum(items) >= problem.min_per_jd[jd])
    weights = [round(score * scale) for _, _, score in problem.edges]
    model.maximize(sum(w * x for w, x in zip(weights, chosen, strict=True)))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_search_workers = workers
    status = solver.solve(model)
    if status == cp_model.INFEASIBLE and problem.min_per_jd:
        msg = "CP-SAT: không đủ ứng viên để mọi JD đạt min_per_jd; hãy hạ mức tối thiểu"
        raise RuntimeError(msg)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        msg = f"CP-SAT không tìm được lời giải (trạng thái {solver.status_name(status)})"
        raise RuntimeError(msg)
    pairs = [edge for var, edge in zip(chosen, problem.edges, strict=True) if solver.value(var)]
    bound = solver.best_objective_bound
    value = solver.objective_value
    gap = 0.0 if status == cp_model.OPTIMAL else (bound - value) / max(abs(bound), 1.0)
    return _solution("cp_sat", pairs, started, optimal=status == cp_model.OPTIMAL, gap=gap)


def _solution(
    name: str,
    pairs: list[tuple[int, int, float]],
    started: float,
    *,
    optimal: bool,
    gap: float | None,
) -> Solution:
    """Đóng gói kết quả và thời gian giải."""
    return Solution(
        solver=name,
        pairs=sorted(pairs),
        objective=round(sum(score for _, _, score in pairs), 6),
        wall_ms=(time.perf_counter() - started) * 1000.0,
        optimal=optimal,
        gap=gap,
    )

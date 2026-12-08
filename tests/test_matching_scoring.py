"""Kiểm tra chấm điểm T2, metric xếp hạng và solver M–N."""

from __future__ import annotations

import json
import random

import numpy as np
import pytest

from benchmarks.matching.metrics import average_precision, ndcg_at, recall_at
from screening_matching.config.paths import find_repo_root
from screening_matching.matching.assign import Problem, solve_cp_sat, solve_lsa, solve_min_cost_flow
from screening_matching.matching.config import load_weights
from screening_matching.matching.features import (
    Vocabulary,
    build_cv_matrix,
    build_jd_matrix,
    location_key,
)
from screening_matching.matching.scoring import score_matrix, top_k

ALIASES = {"tphochiminh": "tphochiminh", "hcm": "tphochiminh", "hanoi": "hanoi"}
JD = {
    "must_have": ["java", "spring_boot"],
    "nice_to_have": ["kafka", "docker"],
    "min_years": 2,
    "seniority": "middle",
    "location": "TP. Hồ Chí Minh",
    "remote_ok": False,
}


def _cv(skills: list[str], months: int, seniority: str, location: str) -> str:
    """Scoring IR tối thiểu."""
    job = {"title": "Dev", "months": months, "skills": skills}
    return json.dumps(
        {"skills": skills, "experiences": [job], "seniority": seniority, "location": location}
    )


def _vocab() -> Vocabulary:
    """Từ vựng nhỏ cho test."""
    names = ["java", "spring_boot", "kafka", "docker", "python"]
    return Vocabulary({name: i for i, name in enumerate(names)}, {}, ALIASES)


def test_full_match_scores_one_and_missing_must_is_penalised() -> None:
    """CV đủ mọi tiêu chí được 1.0; thiếu một must-have bị nhân hệ số cổng."""
    weights = load_weights(find_repo_root().configs / "scoring_weights.toml")
    vocab = _vocab()
    jds = build_jd_matrix({"jd": JD}, vocab)
    rows = [
        ("full", _cv(["java", "spring_boot", "kafka", "docker"], 36, "middle", "HCM")),
        ("no_spring", _cv(["java", "kafka", "docker"], 36, "middle", "HCM")),
        ("python", _cv(["python"], 60, "middle", "HCM")),
    ]
    parts = score_matrix(build_cv_matrix(rows, vocab), jds, weights)
    scores = parts.score[:, 0]
    assert scores[0] == pytest.approx(1.0)
    assert parts.gate[1, 0] == pytest.approx(1 - weights.penalty_per_missing)
    assert scores[0] > scores[1] > scores[2]
    assert parts.relevant_years[2, 0] == 0.0


def test_years_saturate_at_requirement() -> None:
    """Số năm vượt yêu cầu không được thêm điểm (proxy tuổi bị chặn)."""
    weights = load_weights(find_repo_root().configs / "scoring_weights.toml")
    vocab = _vocab()
    jds = build_jd_matrix({"jd": JD}, vocab)
    skills = ["java", "spring_boot", "kafka", "docker"]
    rows = [("a", _cv(skills, 24, "middle", "HCM")), ("b", _cv(skills, 240, "middle", "HCM"))]
    parts = score_matrix(build_cv_matrix(rows, vocab), jds, weights)
    assert parts.score[0, 0] == pytest.approx(parts.score[1, 0])


def test_location_aliases_and_top_k_order() -> None:
    """Cách viết địa điểm khác nhau về cùng khóa; top-K xếp điểm giảm dần, hòa theo hàng."""
    assert location_key("TP. Hồ Chí Minh", ALIASES) == location_key("hcm", ALIASES)
    scores = np.array([[0.2], [0.9], [0.9], [0.1]], dtype=np.float32)
    assert top_k(scores, 3) == [[1, 2, 0]]


def test_ranking_metrics() -> None:
    """NDCG của thứ tự lý tưởng là 1; recall và AP đúng trên ví dụ nhỏ."""
    labels = {"a": 3, "b": 2, "c": 0, "d": 2}
    assert ndcg_at(["a", "b", "d"], labels, 3) == pytest.approx(1.0)
    assert recall_at(["a", "c"], labels, 2) == pytest.approx(1 / 3)
    assert average_precision(["a", "c", "b"], labels) == pytest.approx((1 + 2 / 3) / 3)


def _random_problem(seed: int) -> Problem:
    """Bài toán ngẫu nhiên cỡ nhỏ (seed cố định)."""
    rng = random.Random(seed)  # noqa: S311 — dữ liệu test có seed, không dùng cho mật mã
    edges = sorted(
        {
            (cv, jd): round(rng.random(), 3)
            for cv in range(30)
            for jd in range(5)
            if rng.random() < 0.5
        }.items()
    )
    return Problem(
        cvs=[f"c{i}" for i in range(30)],
        jds=[f"j{i}" for i in range(5)],
        edges=[(cv, jd, score) for (cv, jd), score in edges],
        caps=[1, 2, 3, 4, 5],
        max_jobs_per_cv=1,
    )


def test_solvers_agree_on_optimum() -> None:
    """Min-cost flow, LSA và CP-SAT cho cùng tổng điểm và tôn trọng sức chứa."""
    problem = _random_problem(7)
    mcf = solve_min_cost_flow(problem, 1000)
    lsa = solve_lsa(problem)
    sat = solve_cp_sat(problem, 1000, 10.0)
    assert mcf.objective == pytest.approx(lsa.objective, abs=1e-6)
    assert mcf.objective == pytest.approx(sat.objective, abs=1e-6)
    for jd, cap in enumerate(problem.caps):
        assert sum(1 for _, j, _ in mcf.pairs if j == jd) <= cap
    assert len({cv for cv, _, _ in mcf.pairs}) == len(mcf.pairs)


def test_cp_sat_enforces_minimum_per_jd() -> None:
    """Ràng buộc phụ số người tối thiểu mỗi JD chỉ CP-SAT xử lý được."""
    base = _random_problem(11)
    problem = Problem(base.cvs, base.jds, base.edges, base.caps, 1, min_per_jd={4: 5})
    solution = solve_cp_sat(problem, 1000, 10.0)
    assert sum(1 for _, jd, _ in solution.pairs if jd == 4) == 5

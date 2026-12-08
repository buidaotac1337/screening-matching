"""Kiểm tra lịch tải open-loop và tóm tắt phân vị."""

from __future__ import annotations

import pytest

from benchmarks.load_search import LoadPlan, Sample, Targets, schedule, summarize


def test_schedule_is_seeded_and_matches_rate() -> None:
    """Cùng seed cho cùng lịch; số request xấp xỉ rate × thời gian."""
    plan = LoadPlan(rate=200.0, duration_s=20.0, warmup_s=5.0, seed=3)
    targets = Targets(["jd-1", "jd-2"], ["cv-1"])
    first = schedule(plan, targets)
    assert first == schedule(plan, targets)
    assert len(first) == pytest.approx(200 * 25, rel=0.05)
    assert [at for at, _, _ in first] == sorted(at for at, _, _ in first)
    assert all("{" not in path for _, _, path in first)


def test_summary_drops_warmup() -> None:
    """Mẫu trong warm-up không vào phân vị."""
    plan = LoadPlan(rate=1.0, duration_s=2.0, warmup_s=1.0, seed=0)
    samples = [
        Sample("a", 0.5, 1000.0, 0.0, 0.0, 0.0, ok=True),
        Sample("a", 1.5, 10.0, 0.0, 1.0, 2.0, ok=True),
        Sample("a", 2.5, 20.0, 0.0, 1.0, 2.0, ok=False),
    ]
    result = summarize(samples, plan)
    assert result["requests"] == 2
    assert result["errors"] == 1
    overall = result["overall"]
    assert isinstance(overall, dict)
    assert overall["e2e_p99"] < 1000.0

"""Kiểm thử mô phỏng hàng đợi N–1 (SPEC §5.6)."""

from __future__ import annotations

import random

from benchmarks.n1.simulate import (
    StageSamples,
    max_waiting,
    poisson_arrivals,
    simulate,
    summarize,
)


def rng(seed: int) -> random.Random:
    """Bộ sinh có seed cho mô phỏng."""
    return random.Random(seed)  # noqa: S311 — mô phỏng có seed, không dùng cho mật mã


FIXED = StageSamples(parse=[10.0], extract=[1000.0], normalize=[1.0], score_write=[100.0])


def test_burst_queues_behind_single_slot() -> None:
    """Ba CV đến cùng lúc với một slot thì chờ lần lượt 0, 1, 2 lượt trích xuất."""
    traces = simulate([0.0, 0.0, 0.0], FIXED, slots=1, rng=rng(1))
    waits = [t.extract_start - t.ready for t in traces]
    assert waits == [0.0, 1000.0, 2000.0]
    assert [t.done for t in traces] == [1111.0, 2111.0, 3111.0]
    assert max_waiting(traces) == 2


def test_enough_slots_means_no_wait() -> None:
    """Đủ slot cho mọi CV thì không ai chờ GPU, chỉ có thể chờ writer."""
    traces = simulate([0.0, 0.0, 0.0], FIXED, slots=3, rng=rng(1))
    assert all(t.extract_start == t.ready for t in traces)
    writer_waits = sorted(t.write_wait for t in traces)
    assert writer_waits == [0.0, 100.0, 200.0]
    assert summarize(traces)["max_gpu_queue"] == 0


def test_poisson_arrivals_are_seeded_and_bounded() -> None:
    """Thời điểm đến tăng dần, nằm trong khung và tái lập theo seed."""
    first = poisson_arrivals(50, 60.0, rng(7))
    assert first == sorted(first)
    assert all(0.0 <= t <= 60_000.0 for t in first)
    assert first == poisson_arrivals(50, 60.0, rng(7))

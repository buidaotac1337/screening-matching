"""Test phần thuần của phép đo năng lực: đọc batched-bench, ngân sách, tóm tắt, thống kê."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from benchmarks.capacity.batched import BatchedRow, parse_batched_jsonl
from benchmarks.capacity.budget import (
    build_budget,
    cvs_per_minute,
    recommend_parallel,
    throughput_points,
)
from benchmarks.capacity.extraction import ExtractionSample, is_valid_output
from benchmarks.capacity.extraction_summary import grammar_costs, mean_output_tokens
from benchmarks.capacity.plan import BudgetParams
from benchmarks.capacity.stats import percentile
from benchmarks.capacity.vram import VramRow

PARAMS = BudgetParams(
    daily_cvs=200,
    monthly_cvs=2000,
    window_months=24,
    archive_cvs=400_000,
    open_jds=50,
    lazy_cap_per_jd=200,
    vram_reserve_mib=1024,
    near_max_fraction=0.9,
)


def _row(parallel: int, decode_s: float) -> BatchedRow:
    """Dòng batched-bench với prefill 1 giây, sinh 100 token mỗi chuỗi."""
    return BatchedRow(
        model_id="m",
        prompt_tokens=1000,
        gen_tokens=100,
        parallel=parallel,
        prefill_s=1.0,
        prefill_tps=1000.0 * parallel,
        decode_s=decode_s,
        decode_tps=100.0 * parallel / decode_s,
        total_s=1.0 + decode_s,
    )


def _sample(*, grammar: bool, decode_ms: float, output_tokens: int = 100) -> ExtractionSample:
    """Số đo trích xuất mẫu."""
    return ExtractionSample(
        model_id="m",
        fixture="vi_short",
        language="vi",
        length_class="short",
        parallel=1,
        grammar=grammar,
        prompt_tokens=100,
        cached_tokens=900,
        output_tokens=output_tokens,
        prefill_ms=10.0,
        decode_ms=decode_ms,
        wall_ms=decode_ms + 10.0,
        truncated=False,
        valid_json=grammar,
    )


def test_parse_batched_drops_warmup_and_log_lines() -> None:
    """Dòng log và lượt làm nóng đầu tiên bị bỏ; lượt np=1 sau đó được giữ."""
    line = {"pp": 10, "tg": 5, "t_pp": 1, "speed_pp": 10, "t_tg": 1, "speed_tg": 5, "t": 2}
    text = "\n".join(["main: loading", *(json.dumps(line | {"pl": pl}) for pl in (1, 1, 2))])
    rows = parse_batched_jsonl(text, "m")
    assert [row.parallel for row in rows] == [1, 2]


def test_cvs_per_minute_scales_decode_to_measured_output() -> None:
    """Thời gian decode co giãn theo số token output thực."""
    row = _row(parallel=2, decode_s=2.0)
    # 1 s prefill + 2 s × (200/100) decode = 5 s cho 2 CV → 24 CV/phút.
    assert cvs_per_minute(row, 200.0) == pytest.approx(24.0)
    with pytest.raises(ValueError, match="dương"):
        cvs_per_minute(row, 0.0)


def test_recommend_picks_smallest_near_max_that_fits() -> None:
    """Chọn số slot nhỏ nhất đạt 90% cực đại, bỏ cấu hình không vừa VRAM."""
    rows = [_row(1, 4.0), _row(2, 4.2), _row(4, 4.6), _row(8, 6.0)]
    vram = [
        VramRow("m", parallel, 6144, "f16", 16000, 1000, used, used, started=used is not None)
        for parallel, used in ((1, 7000), (2, 8000), (4, 10000), (8, None))
    ]
    points = throughput_points(rows, {"m": 100.0}, vram, PARAMS)
    assert [p.fits for p in points] == [True, True, True, False]
    chosen = recommend_parallel(points, "m", PARAMS.near_max_fraction)
    assert chosen is not None
    assert chosen.parallel == 4


def test_unmeasured_vram_is_not_excluded() -> None:
    """Cấu hình chưa đo VRAM vẫn được xét, đánh dấu ``fits=None``."""
    points = throughput_points([_row(1, 4.0)], {"m": 100.0}, [], PARAMS)
    assert points[0].fits is None
    assert recommend_parallel(points, "m", 0.9) == points[0]


def test_budget_matches_spec_formulas() -> None:
    """Ngân sách theo công thức §10.3 với R = 25 CV/phút."""
    point = throughput_points([_row(1, 4.0)], {"m": 100.0}, [], PARAMS)[0]
    budget = build_budget(replace(point, cvs_per_min=25.0), PARAMS)
    assert budget.daily_min == pytest.approx(8.0)
    assert budget.window_cvs == 48_000
    assert budget.window_backfill_h == pytest.approx(32.0)
    assert budget.lazy_per_jd_min == pytest.approx(8.0)
    assert budget.burst_h == pytest.approx(50 * 8.0 / 60)


def test_grammar_cost_compares_median_tpot() -> None:
    """Chi phí grammar là tỷ lệ TPOT trung vị bật/tắt trừ 1."""
    samples = [_sample(grammar=True, decode_ms=2200.0), _sample(grammar=False, decode_ms=2000.0)]
    (cost,) = grammar_costs(samples)
    assert cost.overhead == pytest.approx(0.1)
    assert cost.valid_on == 1.0
    assert cost.cache_hit_on == pytest.approx(0.9)
    assert mean_output_tokens(samples) == {"m": 100.0}


def test_is_valid_output_requires_root_keys() -> None:
    """Output hợp lệ phải là object JSON có đủ khóa bắt buộc."""
    required = frozenset({"a"})
    assert is_valid_output('{"a": 1}', required)
    assert not is_valid_output('{"b": 1}', required)
    assert not is_valid_output("not json", required)


def test_percentile_nearest_rank() -> None:
    """Phân vị nearest-rank trên mẫu nhỏ."""
    values = [float(v) for v in range(1, 11)]
    assert percentile(values, 50) == 5.0
    assert percentile(values, 95) == 10.0
    assert percentile([], 50) == 0.0

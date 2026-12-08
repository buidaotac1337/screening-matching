"""Gộp số đo thô thành ``capacity.json`` và in bảng tóm tắt (SPEC §10.3, §10.4)."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from benchmarks.capacity.batched import BatchedRow
from benchmarks.capacity.budget import (
    Budget,
    ThroughputPoint,
    build_budget,
    recommend_parallel,
    throughput_points,
)
from benchmarks.capacity.extraction import ExtractionSample
from benchmarks.capacity.extraction_summary import (
    grammar_costs,
    mean_output_tokens,
    output_tokens_by_group,
)
from benchmarks.capacity.plan import BudgetParams
from benchmarks.capacity.results_io import (
    batched_row,
    extraction_sample,
    read_records,
    to_records,
    vram_row,
)
from benchmarks.capacity.vram import VramRow

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RawResults:
    """Số đo thô đọc từ thư mục kết quả; mục chưa chạy là danh sách rỗng.

    Attributes:
        batched: Kết quả batched-bench.
        vram: Kết quả đo VRAM.
        extraction: Kết quả trích xuất.
        fts: Kết quả FTS5 (dict thô) hoặc ``None``.
    """

    batched: list[BatchedRow]
    vram: list[VramRow]
    extraction: list[ExtractionSample]
    fts: dict[str, object] | None


def raw_path(raw_dir: Path, section: str) -> Path:
    """Đường dẫn file số đo thô của một mục.

    Args:
        raw_dir: Thư mục số đo thô.
        section: Tên mục.

    Returns:
        Đường dẫn file JSON.
    """
    return raw_dir / f"{section}.json"


def load_raw(raw_dir: Path) -> RawResults:
    """Đọc mọi số đo thô hiện có.

    Args:
        raw_dir: Thư mục số đo thô.

    Returns:
        Số đo thô.
    """

    def records(section: str) -> list[dict[str, object]]:
        path = raw_path(raw_dir, section)
        return read_records(path) if path.exists() else []

    fts = records("fts")
    return RawResults(
        batched=[batched_row(item) for item in records("batched")],
        vram=[vram_row(item) for item in records("vram")],
        extraction=[extraction_sample(item) for item in records("extraction")],
        fts=fts[0] if fts else None,
    )


@dataclass(frozen=True, slots=True)
class Analysis:
    """Kết quả phân tích số đo thô.

    Attributes:
        mean_tokens: Token output trung bình mỗi CV theo model.
        points: Thông lượng theo (model, số slot).
        budgets: Ngân sách của cấu hình được chọn cho từng model.
    """

    mean_tokens: dict[str, float]
    points: list[ThroughputPoint]
    budgets: list[Budget]


def analyze(raw: RawResults, params: BudgetParams) -> Analysis:
    """Tính thông lượng, chọn số slot và lập ngân sách cho từng model.

    Args:
        raw: Số đo thô.
        params: Tham số ngân sách.

    Returns:
        Kết quả phân tích.
    """
    tokens = mean_output_tokens(raw.extraction)
    points = throughput_points(raw.batched, tokens, raw.vram, params)
    budgets: list[Budget] = []
    for model_id in sorted({point.model_id for point in points}):
        chosen = recommend_parallel(points, model_id, params.near_max_fraction)
        if chosen is not None:
            budgets.append(build_budget(chosen, params))
    return Analysis(mean_tokens=tokens, points=points, budgets=budgets)


def build_report(raw: RawResults, analysis: Analysis, params: BudgetParams) -> dict[str, object]:
    """Dựng nội dung ``capacity.json`` (chưa gồm manifest).

    Args:
        raw: Số đo thô.
        analysis: Kết quả phân tích.
        params: Tham số ngân sách.

    Returns:
        Báo cáo dạng dict.
    """
    return {
        "budget_params": asdict(params),
        "mean_output_tokens": analysis.mean_tokens,
        "output_tokens": [asdict(row) for row in output_tokens_by_group(raw.extraction)],
        "grammar": [asdict(row) for row in grammar_costs(raw.extraction)],
        "throughput": [asdict(point) for point in analysis.points],
        "vram": to_records(list(raw.vram)),
        "fts": raw.fts,
        "recommendations": {budget.model_id: asdict(budget) for budget in analysis.budgets},
    }


def log_summary(raw: RawResults, analysis: Analysis, params: BudgetParams) -> None:
    """In bảng thông lượng, ngân sách, chi phí grammar và FTS ra log.

    Args:
        raw: Số đo thô.
        analysis: Kết quả phân tích.
        params: Tham số ngân sách.
    """
    for point in analysis.points:
        LOGGER.info(
            "%-22s np=%d  %6.1f CV/phút  %5.1f tok/s/req  vừa VRAM=%s",
            point.model_id,
            point.parallel,
            point.cvs_per_min,
            point.decode_tps_per_sequence,
            point.fits,
        )
    for budget in analysis.budgets:
        LOGGER.info(
            "%s np=%d: ngày %.1f phút | cửa sổ %d CV %.1f giờ | kho %.1f giờ "
            "| lazy/JD %.1f phút | %d JD %.1f giờ",
            budget.model_id,
            budget.parallel,
            budget.daily_min,
            budget.window_cvs,
            budget.window_backfill_h,
            budget.archive_backfill_h,
            budget.lazy_per_jd_min,
            params.open_jds,
            budget.burst_h,
        )
    for cost in grammar_costs(raw.extraction):
        LOGGER.info("grammar %s", json.dumps(asdict(cost), ensure_ascii=False))
    if raw.fts is not None:
        LOGGER.info("fts %s", json.dumps(raw.fts, ensure_ascii=False))

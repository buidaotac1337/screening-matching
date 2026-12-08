"""Chạy một arm trích xuất trên một tập CV và tính metric tốc độ + chất lượng (SPEC §5.2)."""

from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from benchmarks.capacity.stats import mean, percentile, ratio
from benchmarks.extract.accuracy import Truth, evaluate, unmapped_rate
from screening_matching.ingestion.extractor import ExtractSettings, LlamaExtractor
from screening_matching.ingestion.pipeline import DocOutcome, extract_all, load_documents
from screening_matching.ingestion.session import Arm, llm_service, prepare_run
from screening_matching.repro.run_context import RunContext
from screening_matching.skills.normalizer import Embedder
from screening_matching.typed_mapping import Mapping

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ArmInputs:
    """Đầu vào dùng chung cho các arm.

    Attributes:
        ctx: Ngữ cảnh chạy.
        conn: Kết nối ghi tới DB benchmark.
        data_root: Thư mục chứa ``docs/``.
        embedder: Client embedding.
        log_dir: Thư mục log server.
    """

    ctx: RunContext
    conn: sqlite3.Connection
    data_root: Path
    embedder: Embedder
    log_dir: Path


@dataclass(frozen=True, slots=True)
class ArmRun:
    """Kết quả chạy một arm.

    Attributes:
        arm: Cấu hình.
        run_id: Mã lần chạy.
        manifest_hash: Hash manifest.
        outcomes: Kết quả từng CV.
        extract_s: Thời gian từ request đầu tới kết quả cuối (không tính parse).
    """

    arm: Arm
    run_id: str
    manifest_hash: str
    outcomes: list[DocOutcome]
    extract_s: float


def run_arm(inputs: ArmInputs, arm: Arm, doc_ids: list[str]) -> ArmRun:
    """Khởi động server cho arm, chạy cả tập và ghi kết quả vào DB benchmark.

    Args:
        inputs: Đầu vào dùng chung.
        arm: Cấu hình chạy.
        doc_ids: CV cần trích xuất.

    Returns:
        Kết quả.
    """
    prepared = prepare_run(inputs.ctx, arm, inputs.embedder)
    docs = load_documents(inputs.conn, inputs.data_root, doc_ids)
    settings = ExtractSettings(
        system=prepared.system,
        schema=prepared.spec.schema if arm.grammar else None,
        sampling=inputs.ctx.runtime.sampling,
        cache_prompt=arm.cache_prompt,
        workers=arm.parallel,
    )
    LOGGER.info("arm %s: %d CV", arm.label, len(docs))
    with llm_service(inputs.ctx, arm, inputs.log_dir) as base_url:
        started = time.perf_counter()
        outcomes = extract_all(inputs.conn, LlamaExtractor(base_url, settings), prepared.spec, docs)
        elapsed = time.perf_counter() - started
    parse_s = sum(item.parse_ms for item in outcomes) / 1000.0
    return ArmRun(
        arm=arm,
        run_id=prepared.spec.run_id,
        manifest_hash=prepared.spec.manifest_hash,
        outcomes=outcomes,
        extract_s=max(elapsed - parse_s, 1e-9),
    )


def speed_metrics(run: ArmRun) -> dict[str, float]:
    """Metric tốc độ của §5.2.

    TTFT xấp xỉ bằng thời gian end-to-end trừ thời gian decode do server báo (gồm chờ hàng đợi
    và prefill), vì request không stream.

    Args:
        run: Kết quả chạy.

    Returns:
        Metric đã làm tròn.
    """
    items = [item.result for item in run.outcomes]
    timings = [item.timings for item in items]
    prompt_n = sum(t.prompt_n for t in timings)
    cache_n = sum(t.cache_n for t in timings)
    ttft = [item.wall_ms - item.timings.predicted_ms for item in items]
    tpot = [t.predicted_ms / (t.predicted_n - 1) for t in timings if t.predicted_n > 1]
    metrics = {
        "cvs": float(len(items)),
        "cv_per_min": len(items) / run.extract_s * 60.0,
        "uncached_input_tokens_per_cv": mean([float(t.prompt_n) for t in timings]),
        "cached_input_tokens_per_cv": mean([float(t.cache_n) for t in timings]),
        "prefill_ms_per_cv": mean([t.prompt_ms for t in timings]),
        "output_tokens_per_cv": mean([float(t.predicted_n) for t in timings]),
        "ttft_ms_p50": percentile(ttft, 50),
        "ttft_ms_p95": percentile(ttft, 95),
        "tpot_ms_mean": mean(tpot),
        "kv_hit_rate": ratio(cache_n, cache_n + prompt_n),
        "parse_ms_per_cv": mean([item.parse_ms for item in run.outcomes]),
        "norm_ms_per_cv": mean([item.norm_ms for item in run.outcomes]),
    }
    return {name: round(value, 4) for name, value in metrics.items()}


def quality_metrics(run: ArmRun, truth: dict[str, Truth]) -> dict[str, object]:
    """Metric chất lượng của §5.1 cho một lần chạy.

    Args:
        run: Kết quả chạy.
        truth: Ground truth của các CV đã chạy.

    Returns:
        Tỷ lệ lỗi và độ chính xác theo nhóm.
    """
    outcomes = run.outcomes
    count = len(outcomes)
    predictions: dict[str, Mapping | None] = {item.doc_id: item.scoring for item in outcomes}
    return {
        "truncation_rate": round(ratio(sum(o.result.truncated for o in outcomes), count), 4),
        "valid_rate": round(ratio(sum(o.valid for o in outcomes), count), 4),
        "ungrounded_cv_rate": round(ratio(sum(o.ungrounded > 0 for o in outcomes), count), 4),
        "ungrounded_values_per_cv": round(mean([float(o.ungrounded) for o in outcomes]), 4),
        "unmapped_rate": unmapped_rate(predictions),
        "accuracy": evaluate(predictions, {k: v for k, v in truth.items() if k in predictions}),
    }


def arm_report(run: ArmRun, truth: dict[str, Truth]) -> dict[str, object]:
    """Báo cáo đầy đủ của một arm (ghi JSON).

    Args:
        run: Kết quả chạy.
        truth: Ground truth.

    Returns:
        Dict kết quả.
    """
    arm = run.arm
    return {
        "arm": {
            "model": arm.model_id,
            "mode": arm.mode,
            "parallel": arm.parallel,
            "prompt": arm.prompt,
            "grammar": arm.grammar,
            "cache_prompt": arm.cache_prompt,
        },
        "run_id": run.run_id,
        "manifest_hash": run.manifest_hash,
        "speed": speed_metrics(run),
        "quality": quality_metrics(run, truth),
    }

"""Đo tốc độ prefill/decode thô theo mức song song bằng ``llama-batched-bench`` (§10.4 mục 1)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Final

from benchmarks.capacity.plan import BatchedPlan
from screening_matching.llm.binaries import run_tool
from screening_matching.repro.model_check import require_verified
from screening_matching.repro.run_context import RunContext
from screening_matching.typed_mapping import as_mapping, get_float, get_int

LOGGER = logging.getLogger(__name__)
# Một lượt chạy toàn bộ lưới có thể mất vài phút với model 9B.
BENCH_TIMEOUT_S: Final = 1800.0
# Lượt song song=1 đầu tiên chỉ để làm nóng GPU, bị loại khỏi kết quả.
WARMUP_PARALLEL: Final = 1


@dataclass(frozen=True, slots=True)
class BatchedRow:
    """Một dòng kết quả của ``llama-batched-bench``.

    Attributes:
        model_id: Model được đo.
        prompt_tokens: Số token prompt mỗi chuỗi.
        gen_tokens: Số token sinh mỗi chuỗi.
        parallel: Số chuỗi chạy song song.
        prefill_s: Tổng thời gian prefill (giây).
        prefill_tps: Tốc độ prefill tổng (token/giây).
        decode_s: Tổng thời gian decode (giây).
        decode_tps: Tốc độ decode tổng (token/giây).
        total_s: Tổng thời gian (giây).
    """

    model_id: str
    prompt_tokens: int
    gen_tokens: int
    parallel: int
    prefill_s: float
    prefill_tps: float
    decode_s: float
    decode_tps: float
    total_s: float

    @property
    def decode_tps_per_sequence(self) -> float:
        """Tốc độ decode mà mỗi chuỗi cảm nhận được (token/giây)."""
        return self.decode_tps / self.parallel


def build_batched_argv(
    bench_path: str, model_path: str, device: str, plan: BatchedPlan
) -> list[str]:
    """Dựng dòng lệnh ``llama-batched-bench``.

    Context được cấp đủ cho mức song song lớn nhất; danh sách song song thêm một lượt làm nóng.

    Args:
        bench_path: Đường dẫn binary.
        model_path: File GGUF.
        device: Thiết bị offload.
        plan: Kế hoạch đo.

    Returns:
        Danh sách tham số.
    """
    longest = max(plan.prompt_tokens) + max(plan.gen_tokens)
    ctx = max(plan.parallel) * longest
    parallel = [WARMUP_PARALLEL, *plan.parallel]
    return [
        bench_path,
        *("-m", model_path, "-dev", device, "-ngl", "99", "-fa", "auto"),
        *("-c", str(ctx)),
        *("-npp", ",".join(map(str, plan.prompt_tokens))),
        *("-ntg", ",".join(map(str, plan.gen_tokens))),
        *("-npl", ",".join(map(str, parallel))),
        *("--output-format", "jsonl"),
    ]


def parse_batched_jsonl(text: str, model_id: str) -> list[BatchedRow]:
    """Đọc output JSONL, bỏ qua dòng log và dòng làm nóng.

    Args:
        text: Output của ``llama-batched-bench --output-format jsonl``.
        model_id: Model được đo.

    Returns:
        Các dòng kết quả theo thứ tự xuất hiện (đã bỏ lượt làm nóng đầu tiên).
    """
    rows: list[BatchedRow] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("{"):
            continue
        data = as_mapping(json.loads(stripped), "dòng batched-bench")
        rows.append(
            BatchedRow(
                model_id=model_id,
                prompt_tokens=get_int(data, "pp"),
                gen_tokens=get_int(data, "tg"),
                parallel=get_int(data, "pl"),
                prefill_s=get_float(data, "t_pp"),
                prefill_tps=get_float(data, "speed_pp"),
                decode_s=get_float(data, "t_tg"),
                decode_tps=get_float(data, "speed_tg"),
                total_s=get_float(data, "t"),
            )
        )
    # Với mỗi cặp (pp, tg), lượt đầu là lượt làm nóng.
    seen: set[tuple[int, int]] = set()
    measured: list[BatchedRow] = []
    for row in rows:
        key = (row.prompt_tokens, row.gen_tokens)
        if key not in seen and row.parallel == WARMUP_PARALLEL:
            seen.add(key)
            continue
        measured.append(row)
    return measured


def run_batched(ctx: RunContext, plan: BatchedPlan) -> list[BatchedRow]:
    """Chạy ``llama-batched-bench`` cho từng model trong kế hoạch.

    Args:
        ctx: Ngữ cảnh chạy.
        plan: Kế hoạch đo.

    Returns:
        Kết quả của mọi model.
    """
    rows: list[BatchedRow] = []
    for model_id in plan.models:
        check = require_verified(ctx.model(model_id), ctx.local.models_dir)
        argv = build_batched_argv(
            str(ctx.binaries.batched_bench), str(check.path), ctx.runtime.engine.device, plan
        )
        LOGGER.info("batched-bench: %s", model_id)
        rows.extend(parse_batched_jsonl(run_tool(argv, timeout_s=BENCH_TIMEOUT_S), model_id))
    return rows

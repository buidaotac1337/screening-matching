"""Đo VRAM thực dùng theo số slot và kiểu KV cache (§10.4 mục 3).

Cách đo: đọc bộ nhớ dedicated của GPU (bộ đếm hiệu năng Windows) trước khi khởi động server
và khi server đã nạp model cùng KV cache. Hiệu số ở cấp adapter là con số chính; bộ nhớ
của riêng tiến trình server được ghi kèm để đối chiếu.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

from benchmarks.capacity.plan import VramPlan
from screening_matching.config.runtime import RuntimeProfile
from screening_matching.llm.engine_info import probe_device
from screening_matching.llm.gpu_memory import probe_gpu_memory
from screening_matching.llm.server import LlamaServer, ServerLaunch, ServerStartError
from screening_matching.repro.model_check import require_verified
from screening_matching.repro.run_context import RunContext

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VramRow:
    """VRAM đo được cho một cấu hình server.

    Attributes:
        model_id: Model.
        parallel: Số slot.
        ctx_per_slot: Context mỗi slot.
        cache_type: Kiểu KV cache.
        total_mib: Tổng VRAM của thiết bị.
        adapter_before_mib: VRAM adapter đang dùng trước khi khởi động.
        adapter_loaded_mib: VRAM adapter đang dùng khi server sẵn sàng;
            ``None`` nếu không khởi động được.
        process_mib: VRAM của riêng tiến trình server; ``None`` nếu không khởi động được.
        started: Server có khởi động thành công không.
    """

    model_id: str
    parallel: int
    ctx_per_slot: int
    cache_type: str
    total_mib: int
    adapter_before_mib: int
    adapter_loaded_mib: int | None
    process_mib: int | None
    started: bool

    @property
    def used_mib(self) -> int | None:
        """VRAM server chiếm (MiB), theo hiệu số adapter; ``None`` nếu không khởi động được."""
        if self.adapter_loaded_mib is None:
            return None
        return self.adapter_loaded_mib - self.adapter_before_mib

    @property
    def free_loaded_mib(self) -> int | None:
        """VRAM còn trống khi server chạy (MiB); ``None`` nếu không khởi động được."""
        if self.adapter_loaded_mib is None:
            return None
        return self.total_mib - self.adapter_loaded_mib


def measure_vram(ctx: RunContext, plan: VramPlan, log_dir: Path) -> list[VramRow]:
    """Khởi động server với từng tổ hợp (model, kiểu cache, số slot) và đo VRAM.

    Args:
        ctx: Ngữ cảnh chạy.
        plan: Kế hoạch đo.
        log_dir: Thư mục ghi log server.

    Returns:
        Kết quả mọi tổ hợp, kể cả tổ hợp không khởi động được (thiếu VRAM).
    """
    total_mib = probe_device(ctx.binaries, ctx.runtime.engine.device).total_mib
    rows: list[VramRow] = []
    for model_id in plan.models:
        model_path = require_verified(ctx.model(model_id), ctx.local.models_dir).path
        for cache_type in plan.cache_types:
            for parallel in plan.parallel:
                launch = _launch(ctx, plan, model_path, cache_type, parallel, log_dir)
                LOGGER.info("vram: %s %s np=%d", model_id, cache_type, parallel)
                before = probe_gpu_memory().adapter_mib
                loaded, process = _measure_loaded(ctx, launch)
                rows.append(
                    VramRow(
                        model_id=model_id,
                        parallel=parallel,
                        ctx_per_slot=plan.ctx_per_slot,
                        cache_type=cache_type,
                        total_mib=total_mib,
                        adapter_before_mib=before,
                        adapter_loaded_mib=loaded,
                        process_mib=process,
                        started=loaded is not None,
                    )
                )
    return rows


def _launch(
    ctx: RunContext,
    plan: VramPlan,
    model_path: Path,
    cache_type: str,
    parallel: int,
    log_dir: Path,
) -> ServerLaunch:
    """Tham số khởi động server cho một tổ hợp đo."""
    profile = ctx.runtime.profile("throughput").with_overrides(
        n_parallel=parallel, ctx_per_slot=plan.ctx_per_slot
    )
    return ServerLaunch(
        model_path=model_path,
        device=ctx.runtime.engine.device,
        profile=_with_cache_type(profile, cache_type),
        seed=ctx.runtime.sampling.seed,
        log_path=log_dir / f"vram-{model_path.stem}-{cache_type}-np{parallel}.log",
    )


def _measure_loaded(ctx: RunContext, launch: ServerLaunch) -> tuple[int | None, int | None]:
    """Khởi động server, đọc VRAM adapter và tiến trình; ``(None, None)`` nếu không lên."""
    try:
        with LlamaServer(ctx.binaries, launch) as server:
            snapshot = probe_gpu_memory()
            return snapshot.adapter_mib, snapshot.process_mib(server.pid)
    except ServerStartError as error:
        LOGGER.warning("không khởi động được: %s", str(error)[:200])
        return None, None


def _with_cache_type(profile: RuntimeProfile, cache_type: str) -> RuntimeProfile:
    """Đặt cùng một kiểu dữ liệu cho cả K và V."""
    return replace(profile, cache_type_k=cache_type, cache_type_v=cache_type)

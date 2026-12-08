"""Cấu hình engine llama.cpp, chế độ chạy và tham số sampling từ ``configs/runtime.toml``."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.typed_mapping import (
    Mapping,
    get_bool,
    get_float,
    get_int,
    get_str,
    get_table,
)


@dataclass(frozen=True, slots=True)
class EnginePin:
    """Bản build llama.cpp được ghim.

    Attributes:
        build: Số build (ví dụ ``12633``).
        commit: Commit rút gọn của build.
        backend: Backend GPU (``vulkan`` hoặc ``hip``).
        device: Tên thiết bị llama.cpp dùng để offload (ví dụ ``Vulkan0``).
    """

    build: int
    commit: str
    backend: str
    device: str


@dataclass(frozen=True, slots=True)
class RuntimeProfile:
    """Tham số khởi động ``llama-server`` cho một chế độ chạy (SPEC §4C).

    Attributes:
        name: Tên chế độ (``audit`` hoặc ``throughput``).
        n_parallel: Số slot song song.
        ctx_per_slot: Context (token) dành cho mỗi slot.
        n_batch: Batch logic.
        n_ubatch: Batch vật lý.
        n_gpu_layers: Số layer đưa lên GPU.
        flash_attn: ``on``, ``off`` hoặc ``auto``.
        cache_prompt: Bật tái sử dụng prefix cache.
        cache_type_k: Kiểu dữ liệu K trong KV cache.
        cache_type_v: Kiểu dữ liệu V trong KV cache.
    """

    name: str
    n_parallel: int
    ctx_per_slot: int
    n_batch: int
    n_ubatch: int
    n_gpu_layers: int
    flash_attn: str
    cache_prompt: bool
    cache_type_k: str
    cache_type_v: str

    @property
    def total_ctx(self) -> int:
        """Tổng context của server = số slot × context mỗi slot."""
        return self.n_parallel * self.ctx_per_slot

    def with_overrides(
        self,
        *,
        n_parallel: int | None = None,
        ctx_per_slot: int | None = None,
        cache_prompt: bool | None = None,
    ) -> RuntimeProfile:
        """Tạo bản sao với số slot, context hoặc prefix cache khác (dùng khi đo nhiều mức).

        Args:
            n_parallel: Số slot mới, hoặc ``None`` để giữ nguyên.
            ctx_per_slot: Context mỗi slot mới, hoặc ``None`` để giữ nguyên.
            cache_prompt: Bật/tắt prefix cache, hoặc ``None`` để giữ nguyên.

        Returns:
            Profile mới.
        """
        return replace(
            self,
            n_parallel=self.n_parallel if n_parallel is None else n_parallel,
            ctx_per_slot=self.ctx_per_slot if ctx_per_slot is None else ctx_per_slot,
            cache_prompt=self.cache_prompt if cache_prompt is None else cache_prompt,
        )


@dataclass(frozen=True, slots=True)
class SamplingParams:
    """Tham số sampling dùng chung cho mọi lệnh gọi trích xuất.

    Attributes:
        temperature: Nhiệt độ.
        top_p: Nucleus sampling.
        top_k: Top-k (``1`` = greedy).
        seed: Seed của sampler.
        max_tokens: Số token output tối đa.
    """

    temperature: float
    top_p: float
    top_k: int
    seed: int
    max_tokens: int


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    """Toàn bộ nội dung ``runtime.toml``.

    Attributes:
        engine: Bản build được ghim.
        profiles: Các chế độ chạy theo tên.
        sampling: Tham số sampling.
    """

    engine: EnginePin
    profiles: dict[str, RuntimeProfile]
    sampling: SamplingParams

    def profile(self, name: str) -> RuntimeProfile:
        """Lấy chế độ chạy theo tên.

        Args:
            name: Tên chế độ.

        Returns:
            Profile tương ứng.

        Raises:
            ConfigError: Nếu không có chế độ này.
        """
        if name not in self.profiles:
            msg = f"không có chế độ chạy '{name}' trong runtime.toml"
            raise ConfigError(msg)
        return self.profiles[name]


def load_runtime(path: Path) -> RuntimeConfig:
    """Đọc ``runtime.toml``.

    Args:
        path: Đường dẫn file.

    Returns:
        Cấu hình đã đọc.
    """
    root = read_toml(path)
    profiles = get_table(root, "profiles")
    return RuntimeConfig(
        engine=_parse_engine(get_table(root, "engine")),
        profiles={name: _parse_profile(name, get_table(profiles, name)) for name in profiles},
        sampling=_parse_sampling(get_table(root, "sampling")),
    )


def _parse_engine(table: Mapping) -> EnginePin:
    """Chuyển bảng ``[engine]`` thành ``EnginePin``."""
    return EnginePin(
        build=get_int(table, "build"),
        commit=get_str(table, "commit"),
        backend=get_str(table, "backend"),
        device=get_str(table, "device"),
    )


def _parse_profile(name: str, table: Mapping) -> RuntimeProfile:
    """Chuyển một bảng ``[profiles.*]`` thành ``RuntimeProfile``."""
    return RuntimeProfile(
        name=name,
        n_parallel=get_int(table, "n_parallel"),
        ctx_per_slot=get_int(table, "ctx_per_slot"),
        n_batch=get_int(table, "n_batch"),
        n_ubatch=get_int(table, "n_ubatch"),
        n_gpu_layers=get_int(table, "n_gpu_layers"),
        flash_attn=get_str(table, "flash_attn"),
        cache_prompt=get_bool(table, "cache_prompt"),
        cache_type_k=get_str(table, "cache_type_k"),
        cache_type_v=get_str(table, "cache_type_v"),
    )


def _parse_sampling(table: Mapping) -> SamplingParams:
    """Chuyển bảng ``[sampling]`` thành ``SamplingParams``."""
    return SamplingParams(
        temperature=get_float(table, "temperature"),
        top_p=get_float(table, "top_p"),
        top_k=get_int(table, "top_k"),
        seed=get_int(table, "seed"),
        max_tokens=get_int(table, "max_tokens"),
    )

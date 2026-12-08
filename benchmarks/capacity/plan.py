"""Kế hoạch đo năng lực đọc từ ``configs/capacity.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.typed_mapping import (
    Mapping,
    get_float,
    get_int,
    get_int_list,
    get_str,
    get_str_list,
    get_table,
)


@dataclass(frozen=True, slots=True)
class BatchedPlan:
    """Đo tốc độ prefill/decode thô bằng ``llama-batched-bench``.

    Attributes:
        models: Id model cần đo.
        prompt_tokens: Các độ dài prompt.
        gen_tokens: Các độ dài output.
        parallel: Các mức song song.
    """

    models: tuple[str, ...]
    prompt_tokens: tuple[int, ...]
    gen_tokens: tuple[int, ...]
    parallel: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class VramPlan:
    """Đo VRAM theo số slot và kiểu KV cache.

    Attributes:
        models: Id model cần đo.
        parallel: Các mức số slot.
        ctx_per_slot: Context mỗi slot.
        cache_types: Kiểu KV cache (áp dụng cho cả K và V).
    """

    models: tuple[str, ...]
    parallel: tuple[int, ...]
    ctx_per_slot: int
    cache_types: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExtractionPlan:
    """Đo số token output với schema nháp và chi phí grammar.

    Attributes:
        models: Id model cần đo.
        fixtures_dir: Thư mục CV mẫu (tương đối so với repo).
        prompt: File prompt (tương đối so với repo).
        schema: File JSON schema (tương đối so với repo).
        parallel: Các mức song song khi so grammar bật/tắt.
        ctx_per_slot: Context mỗi slot.
    """

    models: tuple[str, ...]
    fixtures_dir: str
    prompt: str
    schema: str
    parallel: tuple[int, ...]
    ctx_per_slot: int


@dataclass(frozen=True, slots=True)
class FtsPlan:
    """Đo độ trễ truy vấn FTS5 trên kho văn bản giả lập.

    Attributes:
        documents: Số văn bản.
        words_per_document: Số từ mỗi văn bản.
        vocabulary_size: Số từ khác nhau.
        queries: Số truy vấn đo.
        terms_per_query: Số từ khóa OR trong mỗi truy vấn.
        top_k: Số kết quả lấy về.
        seed: Seed sinh dữ liệu.
    """

    documents: int
    words_per_document: int
    vocabulary_size: int
    queries: int
    terms_per_query: int
    top_k: int
    seed: int


@dataclass(frozen=True, slots=True)
class BudgetParams:
    """Tham số khối lượng công việc cho bảng ngân sách (SPEC §10.3).

    Attributes:
        daily_cvs: CV mới mỗi ngày (cao điểm).
        monthly_cvs: CV mới mỗi tháng.
        window_months: Độ dài cửa sổ T0 (tháng).
        archive_cvs: Tổng số CV trong kho.
        open_jds: Số JD đang mở.
        lazy_cap_per_jd: Số CV trích xuất lazy tối đa mỗi JD.
        vram_reserve_mib: VRAM chừa lại cho hệ thống.
        near_max_fraction: Tỷ lệ thông lượng tối đa đủ để chọn số slot nhỏ hơn.
    """

    daily_cvs: int
    monthly_cvs: int
    window_months: int
    archive_cvs: int
    open_jds: int
    lazy_cap_per_jd: int
    vram_reserve_mib: int
    near_max_fraction: float


@dataclass(frozen=True, slots=True)
class CapacityPlan:
    """Toàn bộ kế hoạch đo.

    Attributes:
        batched: Mục đo tốc độ thô.
        vram: Mục đo VRAM.
        extraction: Mục đo output và grammar.
        fts: Mục đo FTS5.
        budget: Tham số ngân sách.
    """

    batched: BatchedPlan
    vram: VramPlan
    extraction: ExtractionPlan
    fts: FtsPlan
    budget: BudgetParams


def load_plan(path: Path) -> CapacityPlan:
    """Đọc ``capacity.toml``.

    Args:
        path: Đường dẫn file.

    Returns:
        Kế hoạch đo.
    """
    root = read_toml(path)
    return CapacityPlan(
        batched=_batched(get_table(root, "batched")),
        vram=_vram(get_table(root, "vram")),
        extraction=_extraction(get_table(root, "extraction")),
        fts=_fts(get_table(root, "fts")),
        budget=_budget(get_table(root, "budget")),
    )


def _batched(table: Mapping) -> BatchedPlan:
    """Đọc mục ``[batched]``."""
    return BatchedPlan(
        models=get_str_list(table, "models"),
        prompt_tokens=get_int_list(table, "prompt_tokens"),
        gen_tokens=get_int_list(table, "gen_tokens"),
        parallel=get_int_list(table, "parallel"),
    )


def _vram(table: Mapping) -> VramPlan:
    """Đọc mục ``[vram]``."""
    return VramPlan(
        models=get_str_list(table, "models"),
        parallel=get_int_list(table, "parallel"),
        ctx_per_slot=get_int(table, "ctx_per_slot"),
        cache_types=get_str_list(table, "cache_types"),
    )


def _extraction(table: Mapping) -> ExtractionPlan:
    """Đọc mục ``[extraction]``."""
    return ExtractionPlan(
        models=get_str_list(table, "models"),
        fixtures_dir=get_str(table, "fixtures_dir"),
        prompt=get_str(table, "prompt"),
        schema=get_str(table, "schema"),
        parallel=get_int_list(table, "parallel"),
        ctx_per_slot=get_int(table, "ctx_per_slot"),
    )


def _fts(table: Mapping) -> FtsPlan:
    """Đọc mục ``[fts]``."""
    return FtsPlan(
        documents=get_int(table, "documents"),
        words_per_document=get_int(table, "words_per_document"),
        vocabulary_size=get_int(table, "vocabulary_size"),
        queries=get_int(table, "queries"),
        terms_per_query=get_int(table, "terms_per_query"),
        top_k=get_int(table, "top_k"),
        seed=get_int(table, "seed"),
    )


def _budget(table: Mapping) -> BudgetParams:
    """Đọc mục ``[budget]``."""
    return BudgetParams(
        daily_cvs=get_int(table, "daily_cvs"),
        monthly_cvs=get_int(table, "monthly_cvs"),
        window_months=get_int(table, "window_months"),
        archive_cvs=get_int(table, "archive_cvs"),
        open_jds=get_int(table, "open_jds"),
        lazy_cap_per_jd=get_int(table, "lazy_cap_per_jd"),
        vram_reserve_mib=get_int(table, "vram_reserve_mib"),
        near_max_fraction=get_float(table, "near_max_fraction"),
    )

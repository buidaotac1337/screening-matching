"""Ghi và đọc lại số đo thô dạng JSON, để tính lại ngân sách mà không cần chạy GPU."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from benchmarks.capacity.batched import BatchedRow
from benchmarks.capacity.extraction import ExtractionSample
from benchmarks.capacity.fts import FtsResult
from benchmarks.capacity.vram import VramRow
from screening_matching.typed_mapping import (
    Mapping,
    MappingError,
    as_mapping,
    get_bool,
    get_float,
    get_int,
    get_str,
)

type Record = BatchedRow | VramRow | ExtractionSample | FtsResult


def write_json(path: Path, data: object) -> None:
    """Ghi JSON (UTF-8, thụt lề, khóa sắp xếp) và tạo thư mục cha nếu cần.

    Args:
        path: File đích.
        data: Dữ liệu tuần tự hóa được.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


def to_records(items: list[Record]) -> list[dict[str, object]]:
    """Chuyển danh sách dataclass sang danh sách dict.

    Args:
        items: Số đo.

    Returns:
        Danh sách dict.
    """
    return [asdict(item) for item in items]


def read_records(path: Path) -> list[Mapping]:
    """Đọc file JSON chứa danh sách object.

    Args:
        path: File nguồn.

    Returns:
        Danh sách object.

    Raises:
        MappingError: Nếu nội dung không phải danh sách object.
    """
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        msg = f"{path}: cần một danh sách"
        raise MappingError(msg)
    return [as_mapping(item, str(path)) for item in data]


def batched_row(data: Mapping) -> BatchedRow:
    """Dựng lại ``BatchedRow`` từ dict.

    Args:
        data: Bản ghi.

    Returns:
        Số đo.
    """
    return BatchedRow(
        model_id=get_str(data, "model_id"),
        prompt_tokens=get_int(data, "prompt_tokens"),
        gen_tokens=get_int(data, "gen_tokens"),
        parallel=get_int(data, "parallel"),
        prefill_s=get_float(data, "prefill_s"),
        prefill_tps=get_float(data, "prefill_tps"),
        decode_s=get_float(data, "decode_s"),
        decode_tps=get_float(data, "decode_tps"),
        total_s=get_float(data, "total_s"),
    )


def vram_row(data: Mapping) -> VramRow:
    """Dựng lại ``VramRow`` từ dict.

    Args:
        data: Bản ghi.

    Returns:
        Số đo.
    """
    return VramRow(
        model_id=get_str(data, "model_id"),
        parallel=get_int(data, "parallel"),
        ctx_per_slot=get_int(data, "ctx_per_slot"),
        cache_type=get_str(data, "cache_type"),
        total_mib=get_int(data, "total_mib"),
        adapter_before_mib=get_int(data, "adapter_before_mib"),
        adapter_loaded_mib=_optional_int(data, "adapter_loaded_mib"),
        process_mib=_optional_int(data, "process_mib"),
        started=get_bool(data, "started"),
    )


def extraction_sample(data: Mapping) -> ExtractionSample:
    """Dựng lại ``ExtractionSample`` từ dict.

    Args:
        data: Bản ghi.

    Returns:
        Số đo.
    """
    return ExtractionSample(
        model_id=get_str(data, "model_id"),
        fixture=get_str(data, "fixture"),
        language=get_str(data, "language"),
        length_class=get_str(data, "length_class"),
        parallel=get_int(data, "parallel"),
        grammar=get_bool(data, "grammar"),
        prompt_tokens=get_int(data, "prompt_tokens"),
        cached_tokens=get_int(data, "cached_tokens"),
        output_tokens=get_int(data, "output_tokens"),
        prefill_ms=get_float(data, "prefill_ms"),
        decode_ms=get_float(data, "decode_ms"),
        wall_ms=get_float(data, "wall_ms"),
        truncated=get_bool(data, "truncated"),
        valid_json=get_bool(data, "valid_json"),
    )


def _optional_int(data: Mapping, key: str) -> int | None:
    """Số nguyên có thể là ``null``."""
    return None if data.get(key) is None else get_int(data, key)

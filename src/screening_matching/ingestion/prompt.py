"""Prompt và schema trích xuất: nạp, chèn schema, kiểm tra prefix ổn định (SPEC §4C)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

from screening_matching.typed_mapping import Mapping, as_mapping

# Chỗ chèn schema trong file prompt; dùng thay thế chuỗi để không đụng dấu ngoặc của JSON mẫu.
SCHEMA_PLACEHOLDER: Final = "{schema}"


def load_schema(path: Path) -> Mapping:
    """Đọc JSON schema của IR.

    Args:
        path: File schema.

    Returns:
        Schema dạng dict.
    """
    return as_mapping(json.loads(path.read_text(encoding="utf-8")), "schema")


def render_system_prompt(template: str, schema: Mapping) -> str:
    """Chèn schema (dạng JSON gọn, ổn định) vào prompt.

    Prefix phải giống hệt từng byte giữa các request để prefix cache có tác dụng, nên schema
    được tuần tự hóa với khóa sắp xếp cố định.

    Args:
        template: Nội dung file prompt có chỗ ``{schema}``.
        schema: JSON schema.

    Returns:
        System prompt hoàn chỉnh.
    """
    compact = json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return template.replace(SCHEMA_PLACEHOLDER, compact)


def required_keys(schema: Mapping) -> frozenset[str]:
    """Các khóa bắt buộc ở cấp gốc của schema.

    Args:
        schema: JSON schema.

    Returns:
        Tập khóa bắt buộc.
    """
    required = schema.get("required", [])
    if not isinstance(required, list):
        return frozenset()
    return frozenset(item for item in required if isinstance(item, str))

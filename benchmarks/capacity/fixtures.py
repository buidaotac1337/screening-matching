"""Nạp CV mẫu, prompt và schema cho phép đo trích xuất."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.typed_mapping import Mapping, as_mapping

# Chỗ chèn schema trong file prompt; dùng thay thế chuỗi để không đụng dấu ngoặc của JSON mẫu.
SCHEMA_PLACEHOLDER: Final = "{schema}"


@dataclass(frozen=True, slots=True)
class CvFixture:
    """Một CV mẫu, tên file dạng ``<ngôn ngữ>_<độ dài>.txt``.

    Attributes:
        name: Tên file không phần mở rộng.
        language: Mã ngôn ngữ (``vi``, ``en``).
        length_class: Nhóm độ dài (``short``, ``median``, ``long``).
        text: Nội dung CV.
    """

    name: str
    language: str
    length_class: str
    text: str


def load_fixtures(directory: Path) -> list[CvFixture]:
    """Đọc mọi CV mẫu trong thư mục, sắp theo tên.

    Args:
        directory: Thư mục chứa file ``.txt``.

    Returns:
        Danh sách CV mẫu.
    """
    fixtures: list[CvFixture] = []
    for path in sorted(directory.glob("*.txt")):
        language, _, length_class = path.stem.partition("_")
        fixtures.append(
            CvFixture(
                name=path.stem,
                language=language,
                length_class=length_class,
                text=path.read_text(encoding="utf-8"),
            )
        )
    return fixtures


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

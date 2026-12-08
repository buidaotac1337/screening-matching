"""Tiện ích dựng Markdown và đọc kết quả đo cho ``DESIGN_DRAFT.md``.

Mọi số liệu đi vào bản nháp đều đọc từ file kết quả; file thiếu thì in rõ lệnh cần chạy thay vì
điền số tay (SPEC §6).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from screening_matching.typed_mapping import Mapping

# Từ ngưỡng này số thực in dạng số nguyên có dấu phân cách.
LARGE = 1e6


def table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """Bảng Markdown.

    Args:
        headers: Tiêu đề cột.
        rows: Các dòng.

    Returns:
        Bảng.
    """
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines.extend("| " + " | ".join(fmt(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines)


def fmt(value: object, digits: int = 3) -> str:
    """Định dạng một ô: số thực làm tròn, ``None`` thành gạch ngang.

    Args:
        value: Giá trị.
        digits: Số chữ số thập phân với số thực.

    Returns:
        Chuỗi.
    """
    if value is None:
        return "–"
    if isinstance(value, bool):
        return "có" if value else "không"
    if isinstance(value, float):
        return (
            f"{value:,.{digits}f}".rstrip("0").rstrip(".")
            if abs(value) < LARGE
            else f"{value:,.0f}"
        )
    return str(value)


def dig(data: object, *keys: str | int) -> object:
    """Đi sâu vào JSON, trả ``None`` nếu thiếu bất kỳ khóa nào.

    Args:
        data: JSON.
        *keys: Đường đi.

    Returns:
        Giá trị hoặc ``None``.
    """
    current = data
    for key in keys:
        if not _has(current, key):
            return None
        current = current[key]  # type: ignore[index]  # _has đã kiểm kiểu và khóa
    return current


def _has(container: object, key: str | int) -> bool:
    """``container[key]`` có tồn tại không (dict theo khóa, list theo chỉ số)."""
    if isinstance(container, dict):
        return key in container
    return isinstance(container, list) and isinstance(key, int) and 0 <= key < len(container)


def items(data: object, *keys: str | int) -> list[object]:
    """Như ``dig`` nhưng trả danh sách (rỗng nếu thiếu hoặc sai kiểu).

    Args:
        data: JSON.
        *keys: Đường đi.

    Returns:
        Danh sách.
    """
    value = dig(data, *keys)
    return list(value) if isinstance(value, list) else []


def num(data: object, *keys: str | int) -> float | None:
    """Như ``dig`` nhưng ép về số.

    Args:
        data: JSON.
        *keys: Đường đi.

    Returns:
        Số hoặc ``None``.
    """
    value = dig(data, *keys)
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


@dataclass(frozen=True, slots=True)
class Results:
    """Thư mục ``benchmarks/results``.

    Attributes:
        root: Thư mục.
    """

    root: Path

    def load(self, relative: str) -> Mapping | None:
        """Đọc một file kết quả.

        Args:
            relative: Đường dẫn tương đối.

        Returns:
            Nội dung, hoặc ``None`` nếu chưa có.
        """
        path = self.root / relative
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"items": data}

    def missing(self, relative: str, command: str) -> str:
        """Ghi chú cho kết quả chưa có.

        Args:
            relative: File kết quả.
            command: Lệnh sinh ra nó.

        Returns:
            Dòng Markdown.
        """
        return f"> Chưa đo: thiếu `benchmarks/results/{relative}`. Chạy `{command}`."

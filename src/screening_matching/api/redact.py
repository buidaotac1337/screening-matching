"""Che danh tính trong text CV và output thô của model trước khi trả cho màn "Theo dấu" (§4K, §4L).

Danh tính chỉ xem qua endpoint có audit; các màn khác nhận text đã che.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Final

MASK: Final = "[đã che]"
# Cột của identity_vault được che; năm sinh khớp nguyên từ để không đụng số khác.
TEXT_COLUMNS: Final = ("full_name", "email", "phone", "address")


def identity_values(conn: sqlite3.Connection, doc_id: str) -> list[str]:
    """Các giá trị danh tính của một CV cần che.

    Args:
        conn: Kết nối.
        doc_id: Mã CV.

    Returns:
        Chuỗi cần che (rỗng nếu không có trong vault).
    """
    row = conn.execute(
        "SELECT full_name, email, phone, address, birth_year FROM identity_vault WHERE doc_id = ?",
        (doc_id,),
    ).fetchone()
    if row is None:
        return []
    return [str(value) for value in row if value not in (None, "")]


def redact(text: str, values: list[str]) -> str:
    """Thay mọi lần xuất hiện của các giá trị (không phân biệt hoa thường) bằng ``MASK``.

    Số điện thoại được khớp cả khi khác cách viết khoảng trắng/dấu chấm.

    Args:
        text: Text gốc.
        values: Giá trị danh tính.

    Returns:
        Text đã che.
    """
    for value in sorted(values, key=len, reverse=True):
        if value.isdigit() and len(value) <= 4:  # noqa: PLR2004 — năm sinh: chỉ khớp nguyên từ
            pattern = rf"\b{re.escape(value)}\b"
        elif sum(ch.isdigit() for ch in value) >= 8:  # noqa: PLR2004 — số điện thoại
            digits = [re.escape(ch) for ch in value if ch.isdigit()]
            pattern = r"[\s.\-]?".join(digits)
        else:
            pattern = re.escape(value)
        text = re.sub(pattern, MASK, text, flags=re.IGNORECASE)
    return text

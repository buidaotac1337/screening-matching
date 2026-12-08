"""Xử lý chữ tiếng Việt: chuẩn Unicode, bỏ dấu (SPEC §4A nhiễu, §4D chuẩn hóa)."""

from __future__ import annotations

import unicodedata
from typing import Final

# "đ" không phải chữ ghép nên NFD không tách được dấu; phải đổi tay.
_D_MAP: Final = str.maketrans({"đ": "d", "Đ": "D"})


def to_nfc(text: str) -> str:
    """Đưa text về dạng NFC (dấu ghép sẵn).

    Args:
        text: Text bất kỳ, có thể lẫn NFC và NFD.

    Returns:
        Text dạng NFC.
    """
    return unicodedata.normalize("NFC", text)


def to_nfd(text: str) -> str:
    """Tách dấu thành ký tự tổ hợp (NFD), mô phỏng text copy từ macOS hoặc web cũ.

    Args:
        text: Text NFC.

    Returns:
        Text dạng NFD.
    """
    return unicodedata.normalize("NFD", text)


def strip_diacritics(text: str) -> str:
    """Bỏ toàn bộ dấu tiếng Việt, giữ nguyên chữ cái gốc.

    Args:
        text: Text tiếng Việt.

    Returns:
        Text không dấu ("Hà Nội" → "Ha Noi").
    """
    decomposed = unicodedata.normalize("NFD", text.translate(_D_MAP))
    kept = "".join(char for char in decomposed if not unicodedata.combining(char))
    return unicodedata.normalize("NFC", kept)


def ascii_slug(text: str) -> str:
    """Chuỗi ASCII chữ thường, không khoảng trắng; dùng để dựng email tổng hợp.

    Args:
        text: Text tiếng Việt.

    Returns:
        Chuỗi chỉ gồm ``[a-z0-9]``.
    """
    plain = strip_diacritics(text).lower()
    return "".join(char for char in plain if char.isascii() and char.isalnum())

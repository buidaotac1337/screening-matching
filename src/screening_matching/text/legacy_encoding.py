"""Mã TCVN3 (ABC) cũ: mã hóa để sinh nhiễu (SPEC §4A) và giải mã khi chuẩn hóa (§4D).

Văn bản soạn bằng font ``.VnTime`` lưu mỗi chữ có dấu thành một ký tự Latin-1 (ví dụ "à" là
``µ``). Khi trích text từ PDF/DOCX, ta nhận được chuỗi Latin-1 vô nghĩa như ``Hµ Néi``. Chữ hoa
có dấu thanh dùng chung mã với chữ thường (font hoa ``.VnTimeH`` vẽ chúng thành chữ hoa), nên
giải mã ra chữ thường: mất chữ hoa là chấp nhận được với mục đích tìm kỹ năng.
"""

from __future__ import annotations

import re
from typing import Final

# Bảng TCVN3: chữ Unicode → ký tự mã TCVN3 (đọc như Latin-1).
_LOWER: Final = {
    "à": "µ", "ả": "¶", "ã": "·", "á": "¸", "ạ": "¹",
    "ă": "¨", "ằ": "»", "ẳ": "¼", "ẵ": "½", "ắ": "¾", "ặ": "Æ",
    "â": "©", "ầ": "Ç", "ẩ": "È", "ẫ": "É", "ấ": "Ê", "ậ": "Ë",
    "đ": "®",
    "è": "Ì", "ẻ": "Î", "ẽ": "Ï", "é": "Ð", "ẹ": "Ñ",
    "ê": "ª", "ề": "Ò", "ể": "Ó", "ễ": "Ô", "ế": "Õ", "ệ": "Ö",
    "ì": "×", "ỉ": "Ø", "ĩ": "Ü", "í": "Ý", "ị": "Þ",
    "ò": "ß", "ỏ": "á", "õ": "â", "ó": "ã", "ọ": "ä",
    "ô": "«", "ồ": "å", "ổ": "æ", "ỗ": "ç", "ố": "è", "ộ": "é",
    "ơ": "¬", "ờ": "ê", "ở": "ë", "ỡ": "ì", "ớ": "í", "ợ": "î",
    "ù": "ï", "ủ": "ñ", "ũ": "ò", "ú": "ó", "ụ": "ô",
    "ư": "­", "ừ": "õ", "ử": "ö", "ữ": "÷", "ứ": "ø", "ự": "ù",
    "ỳ": "ú", "ỷ": "û", "ỹ": "ü", "ý": "ý", "ỵ": "þ",
}  # fmt: skip
# Chữ hoa không dấu thanh có mã riêng.
_UPPER_BASE: Final = {"Ă": "¡", "Â": "¢", "Ê": "£", "Ô": "¤", "Ơ": "¥", "Ư": "¦", "Đ": "§"}

_ENCODE: Final = {**_LOWER, **_UPPER_BASE}
for _char, _code in _LOWER.items():
    _ENCODE.setdefault(_char.upper(), _code)
_ENCODE_TABLE: Final = str.maketrans(_ENCODE)
_DECODE_TABLE: Final = str.maketrans(
    {code: char for char, code in {**_LOWER, **_UPPER_BASE}.items()}
)

# Chữ Latin-1 vốn hợp lệ trong tiếng Việt Unicode; không được coi là dấu hiệu của TCVN3.
_VIETNAMESE_LATIN1: Final = frozenset("àáâãèéêìíòóôõùúýÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝ")
# Ký tự mã TCVN3 hầu như không có trong text tiếng Việt Unicode hay tiếng Anh.
_MARKERS: Final = frozenset({*_LOWER.values(), *_UPPER_BASE.values()}) - _VIETNAMESE_LATIN1
# Chữ ngoài Latin-1 của tiếng Việt Unicode (ă, đ, ơ, ư, ạ...): có chúng thì dòng không phải TCVN3.
_UNICODE_VIETNAMESE: Final = re.compile("[Ā-ɏẠ-ỹ]")
MIN_MARKER_RATIO: Final = 0.02


def encode_tcvn3(text: str) -> str:
    """Mã hóa text Unicode (NFC) sang TCVN3, mô phỏng tài liệu soạn bằng font cũ.

    Args:
        text: Text tiếng Việt dạng NFC.

    Returns:
        Chuỗi TCVN3 (mỗi ký tự là một ký tự Latin-1).
    """
    return text.translate(_ENCODE_TABLE)


def decode_tcvn3(text: str) -> str:
    """Giải mã chuỗi TCVN3 về Unicode (chữ có dấu thanh ra chữ thường).

    Args:
        text: Chuỗi TCVN3.

    Returns:
        Text Unicode NFC.
    """
    return text.translate(_DECODE_TABLE)


def looks_like_tcvn3(text: str) -> bool:
    """Đoán một đoạn text có phải TCVN3 bị đọc nhầm hay không.

    Args:
        text: Đoạn text (một dòng hoặc một mục).

    Returns:
        ``True`` nếu tỷ lệ ký tự đặc trưng của TCVN3 vượt ``MIN_MARKER_RATIO``.
    """
    if _UNICODE_VIETNAMESE.search(text):
        return False
    letters = sum(1 for char in text if char.isalpha() or char in _MARKERS)
    if letters == 0:
        return False
    return sum(1 for char in text if char in _MARKERS) / letters >= MIN_MARKER_RATIO

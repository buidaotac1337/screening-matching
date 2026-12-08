"""Đổi tên kỹ năng có ký hiệu (C++, C#, .NET, Node.js...) thành token chữ-số trước FTS5.

Tokenizer ``unicode61`` của FTS5 coi ``+ # . / -`` là dấu phân cách, nên ``C++`` và ``C``
cùng thành token ``c``, ``.NET`` thành ``net``, ``Node.js`` thành ``node`` + ``js``. BM25 khi đó
vừa khớp nhầm vừa sai tần suất. Hàm ở đây phải được gọi ở **cả** lúc index lẫn lúc dựng truy
vấn, với cùng một bảng (``configs/skills/symbol_tokens.csv``), nếu không hai phía sẽ lệch nhau.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError

# Token đích chỉ gồm chữ thường ASCII và số, để unicode61 giữ nguyên thành một token.
TOKEN_PATTERN: Final = re.compile(r"[a-z0-9]+")
# Bên trái không dính chữ/số; bên phải không dính chữ hay ký hiệu (cho phép số: "C++17").
LEFT_BOUNDARY: Final = r"(?<!\w)"
RIGHT_BOUNDARY: Final = r"(?![^\W\d_]|[+#])"


@dataclass(frozen=True, slots=True)
class SymbolTokens:
    """Bảng đổi ký hiệu đã biên dịch.

    Attributes:
        pattern: Regex khớp mọi dạng bề mặt (dài trước, không phân biệt hoa thường).
        tokens: Dạng bề mặt viết thường → token đích.
    """

    pattern: re.Pattern[str]
    tokens: dict[str, str]

    def apply(self, text: str) -> str:
        """Thay mọi dạng bề mặt trong văn bản bằng token đích.

        Args:
            text: Văn bản CV/JD hoặc truy vấn.

        Returns:
            Văn bản đã thay; phần còn lại giữ nguyên.
        """
        return self.pattern.sub(lambda match: self._replace(match, text), text)

    def _replace(self, match: re.Match[str], text: str) -> str:
        """Token đích; tách số phiên bản dính liền ("C++17" → "cpp 17") để "cpp" vẫn khớp."""
        token = self.tokens[match.group(0).lower()]
        end = match.end()
        return f"{token} " if end < len(text) and text[end].isdigit() else token


def build_symbol_tokens(pairs: list[tuple[str, str]]) -> SymbolTokens:
    """Biên dịch bảng đổi từ các cặp (dạng bề mặt, token).

    Args:
        pairs: Các cặp; dạng bề mặt không phân biệt hoa thường.

    Returns:
        Bảng đã biên dịch.

    Raises:
        ConfigError: Nếu bảng rỗng, token không hợp lệ hoặc dạng bề mặt bị lặp.
    """
    if not pairs:
        msg = "bảng ký hiệu rỗng"
        raise ConfigError(msg)
    tokens: dict[str, str] = {}
    for surface, token in pairs:
        key = surface.strip().lower()
        if not key or TOKEN_PATTERN.fullmatch(token) is None:
            msg = f"cặp không hợp lệ: {surface!r} → {token!r}"
            raise ConfigError(msg)
        if key in tokens:
            msg = f"dạng bề mặt bị lặp: {surface!r}"
            raise ConfigError(msg)
        tokens[key] = token
    # Dạng dài đứng trước để "asp.net" thắng ".net".
    alternatives = "|".join(re.escape(key) for key in sorted(tokens, key=len, reverse=True))
    pattern = re.compile(f"{LEFT_BOUNDARY}(?:{alternatives}){RIGHT_BOUNDARY}", re.IGNORECASE)
    return SymbolTokens(pattern=pattern, tokens=tokens)


def load_symbol_tokens(path: Path) -> SymbolTokens:
    """Đọc bảng đổi từ CSV có cột ``surface,token``.

    Args:
        path: File CSV.

    Returns:
        Bảng đã biên dịch.

    Raises:
        ConfigError: Nếu thiếu cột hoặc nội dung không hợp lệ.
    """
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or {"surface", "token"} - set(reader.fieldnames):
            msg = f"{path}: cần cột surface,token"
            raise ConfigError(msg)
        pairs = [(row["surface"], row["token"]) for row in reader]
    return build_symbol_tokens(pairs)

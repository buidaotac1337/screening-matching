"""Hàm băm SHA-256 dùng chung cho file, chuỗi và đối tượng JSON."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Final

# Đọc file theo khối 8 MiB để băm được file GGUF vài GB mà không tốn RAM.
CHUNK_SIZE: Final = 8 * 1024 * 1024


def sha256_bytes(data: bytes) -> str:
    """Băm một chuỗi byte.

    Args:
        data: Dữ liệu cần băm.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Băm một chuỗi văn bản sau khi mã hóa UTF-8.

    Args:
        text: Văn bản cần băm.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return sha256_bytes(text.encode("utf-8"))


def sha256_file(path: Path) -> str:
    """Băm nội dung một file theo từng khối.

    Args:
        path: Đường dẫn file.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json(value: object) -> str:
    """Chuyển đối tượng sang JSON dạng chuẩn để hash ổn định.

    Khóa được sắp xếp, không có khoảng trắng thừa, giữ nguyên ký tự Unicode.

    Args:
        value: Đối tượng tuần tự hóa được bằng ``json``.

    Returns:
        Chuỗi JSON chuẩn.
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_json(value: object) -> str:
    """Băm dạng JSON chuẩn của một đối tượng.

    Args:
        value: Đối tượng tuần tự hóa được bằng ``json``.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return sha256_text(canonical_json(value))


def combine_keys(*parts: str) -> str:
    """Tạo cache key cho một bước từ các thành phần (SPEC §4F).

    Các thành phần được nối bằng ký tự phân cách không xuất hiện trong hash hex, nên
    ``("ab", "c")`` và ``("a", "bc")`` cho ra key khác nhau.

    Args:
        *parts: Các hash hoặc giá trị đầu vào của bước.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return sha256_text("\x1f".join(parts))

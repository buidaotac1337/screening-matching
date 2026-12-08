"""Tiện ích console dùng chung cho các script trong ``tools/``."""

from __future__ import annotations

import io
import sys


def use_utf8_output() -> None:
    """Chuyển stdout và stderr sang UTF-8.

    Console Windows mặc định dùng code page cũ, khiến thông báo tiếng Việt bị lỗi font.
    Stream nào không phải ``TextIOWrapper`` (ví dụ khi test thay bằng buffer) được giữ nguyên.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")

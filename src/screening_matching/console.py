"""Thiết lập console cho mọi điểm vào dòng lệnh (package, tools, benchmarks)."""

from __future__ import annotations

import io
import logging
import sys


def use_utf8_output() -> None:
    """Chuyển stdout và stderr sang UTF-8.

    Console Windows mặc định dùng code page cũ, khiến thông báo tiếng Việt bị lỗi font.
    Stream nào không phải ``TextIOWrapper`` (ví dụ khi test thay bằng buffer) được giữ nguyên.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")


def setup_cli_logging(level: int = logging.INFO) -> None:
    """Bật output UTF-8 và cấu hình logging gọn cho dòng lệnh.

    Args:
        level: Mức log tối thiểu.
    """
    use_utf8_output()
    logging.basicConfig(level=level, format="%(message)s")

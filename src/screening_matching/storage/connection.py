"""Mở kết nối SQLite với các PRAGMA thống nhất cho toàn dự án."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Final

# Chờ khóa ghi tối đa 5 giây trước khi báo SQLITE_BUSY (điểm nghẽn B6).
BUSY_TIMEOUT_MS: Final = 5000


def connect(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    """Mở kết nối tới file SQLite.

    Kết nối ghi bật WAL để reader không chặn writer, và ``synchronous=NORMAL`` (an toàn với
    WAL). Mọi kết nối bật ràng buộc khóa ngoại và trả dòng dạng ``sqlite3.Row``.

    Args:
        path: File cơ sở dữ liệu.
        read_only: Mở ở chế độ chỉ đọc (file phải tồn tại).

    Returns:
        Kết nối đã cấu hình.
    """
    if read_only:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    if not read_only:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn

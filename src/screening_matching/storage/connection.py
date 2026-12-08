"""Mở kết nối SQLite với các PRAGMA thống nhất cho toàn dự án."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Final

# Chờ khóa ghi tối đa 5 giây trước khi báo SQLITE_BUSY (điểm nghẽn B6).
BUSY_TIMEOUT_MS: Final = 5000


def connect(path: Path, *, read_only: bool = False, shared: bool = False) -> sqlite3.Connection:
    """Mở kết nối tới file SQLite.

    Kết nối ghi bật WAL để reader không chặn writer, và ``synchronous=NORMAL`` (an toàn với
    WAL). Mọi kết nối bật ràng buộc khóa ngoại và trả dòng dạng ``sqlite3.Row``.

    Args:
        path: File cơ sở dữ liệu.
        read_only: Mở ở chế độ chỉ đọc (file phải tồn tại).
        shared: Cho phép dùng từ nhiều thread (người gọi tự khóa khi ghi).

    Returns:
        Kết nối đã cấu hình.
    """
    if read_only:
        conn = sqlite3.connect(
            f"file:{path.as_posix()}?mode=ro", uri=True, check_same_thread=not shared
        )
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=not shared)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    if not read_only:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def copy_database(source: Path, target: Path) -> None:
    """Sao chép nhất quán DB đang dùng WAL bằng backup API.

    Args:
        source: DB nguồn.
        target: DB đích (ghi đè).
    """
    for suffix in ("", "-wal", "-shm"):
        target.with_name(target.name + suffix).unlink(missing_ok=True)
    src = connect(source, read_only=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

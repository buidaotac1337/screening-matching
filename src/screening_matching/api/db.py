"""Kết nối SQLite cho API: mỗi luồng một kết nối chỉ đọc; ghi (audit, phân bổ) qua một khóa.

Đo thời gian truy vấn DB riêng với tổng thời gian (SPEC §4G): handler cộng dồn vào
``DbTimer`` của request, middleware đưa ra header.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from screening_matching.storage.connection import connect


@dataclass(slots=True)
class DbTimer:
    """Tổng thời gian truy vấn DB của một request (ms)."""

    total_ms: float = 0.0

    @contextmanager
    def measure(self) -> Iterator[None]:
        """Cộng thời gian của khối ``with`` vào tổng.

        Yields:
            Không có gì.
        """
        started = time.perf_counter()
        try:
            yield
        finally:
            self.total_ms += (time.perf_counter() - started) * 1000.0


@dataclass(slots=True)
class Database:
    """Kết nối tới ``mock_db.sqlite``.

    Attributes:
        path: File DB.
    """

    path: Path
    _local: threading.local = field(default_factory=threading.local)
    _write_lock: threading.Lock = field(default_factory=threading.Lock)

    def reader(self) -> sqlite3.Connection:
        """Kết nối chỉ đọc của luồng hiện tại (tạo khi cần).

        Returns:
            Kết nối.
        """
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = connect(self.path, read_only=True)
            self._local.conn = conn
        return conn

    @contextmanager
    def writer(self) -> Iterator[sqlite3.Connection]:
        """Kết nối ghi dùng chung, tuần tự hóa bằng khóa (một writer, B6).

        Yields:
            Kết nối ghi; commit khi thoát khối.
        """
        with self._write_lock:
            conn = connect(self.path)
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

"""Áp dụng migration SQL theo số thứ tự, ghi phiên bản vào ``PRAGMA user_version``.

Chạy: ``uv run python -m screening_matching.storage.migrate [đường_dẫn_db]``.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import sys
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Final

from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
MAIN_PACKAGE: Final = "screening_matching.storage"
MIGRATION_NAME: Final = re.compile(r"^(?P<version>\d{4})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    """Bộ migration không hợp lệ hoặc áp dụng thất bại."""


@dataclass(frozen=True, slots=True)
class Migration:
    """Một file migration.

    Attributes:
        version: Số thứ tự (bắt đầu từ 1, liên tiếp).
        name: Tên file.
        sql: Nội dung SQL.
    """

    version: int
    name: str
    sql: str


def discover_migrations(package: str = MAIN_PACKAGE) -> list[Migration]:
    """Đọc các file migration đi kèm package, sắp theo số thứ tự.

    Args:
        package: Package chứa thư mục ``migrations/`` (DB chính hoặc DB trạng thái BPMN).

    Returns:
        Danh sách migration.

    Raises:
        MigrationError: Nếu tên file sai mẫu hoặc số thứ tự không liên tiếp từ 1.
    """
    folder = files(package).joinpath("migrations")
    migrations: list[Migration] = []
    for entry in folder.iterdir():
        if not entry.name.endswith(".sql"):
            continue
        match = MIGRATION_NAME.match(entry.name)
        if match is None:
            msg = f"tên migration sai mẫu NNNN_ten.sql: {entry.name}"
            raise MigrationError(msg)
        sql = entry.read_text(encoding="utf-8")
        migrations.append(Migration(int(match["version"]), entry.name, sql))
    migrations.sort(key=lambda item: item.version)
    expected = list(range(1, len(migrations) + 1))
    if [item.version for item in migrations] != expected:
        msg = "số thứ tự migration phải liên tiếp từ 0001"
        raise MigrationError(msg)
    return migrations


def current_version(conn: sqlite3.Connection) -> int:
    """Đọc phiên bản schema hiện tại.

    Args:
        conn: Kết nối SQLite.

    Returns:
        Giá trị ``PRAGMA user_version`` (0 với cơ sở dữ liệu mới).
    """
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0])


def apply_migrations(conn: sqlite3.Connection, migrations: list[Migration]) -> list[int]:
    """Áp dụng các migration chưa chạy, mỗi migration trong một transaction.

    Args:
        conn: Kết nối SQLite.
        migrations: Danh sách từ ``discover_migrations``.

    Returns:
        Các số phiên bản vừa áp dụng (rỗng nếu đã cập nhật).

    Raises:
        MigrationError: Nếu một migration lỗi; transaction của nó được hoàn tác.
    """
    applied: list[int] = []
    for migration in migrations:
        if migration.version <= current_version(conn):
            continue
        script = f"BEGIN;\n{migration.sql}\nPRAGMA user_version = {migration.version};\nCOMMIT;"
        try:
            conn.executescript(script)
        except sqlite3.Error as error:
            conn.rollback()
            msg = f"migration {migration.name} thất bại: {error}"
            raise MigrationError(msg) from error
        applied.append(migration.version)
    return applied


def migrate(path: Path, package: str = MAIN_PACKAGE) -> list[int]:
    """Mở (hoặc tạo) cơ sở dữ liệu và đưa schema lên phiên bản mới nhất.

    Args:
        path: File cơ sở dữ liệu.
        package: Package chứa migration.

    Returns:
        Các phiên bản vừa áp dụng.
    """
    conn = connect(path)
    try:
        return apply_migrations(conn, discover_migrations(package))
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    """Điểm vào dòng lệnh.

    Args:
        argv: Tham số; phần tử đầu (nếu có) là đường dẫn DB, mặc định ``data/mock_db.sqlite``.

    Returns:
        Mã thoát ``0``.
    """
    setup_cli_logging()
    args = sys.argv[1:] if argv is None else argv
    path = Path(args[0]) if args else find_repo_root().data / "mock_db.sqlite"
    applied = migrate(path)
    LOGGER.info("%s: đã áp dụng %s", path, applied or "không có migration mới")
    return 0


if __name__ == "__main__":
    sys.exit(main())

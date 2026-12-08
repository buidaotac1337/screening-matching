"""Test cho migration SQLite (``screening_matching.storage``)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import current_version, discover_migrations, migrate

EXPECTED_TABLES = {
    "documents",
    "doc_text",
    "doc_fts",
    "extraction_runs",
    "match_topk",
    "assignments",
    "review_decisions",
    "audit_log",
    "gt_pair_relevance",
}


def test_migrations_are_numbered_consecutively() -> None:
    """Các migration đánh số liên tục từ 1."""
    versions = [migration.version for migration in discover_migrations()]
    assert versions == list(range(1, len(versions) + 1))


def test_migrate_creates_tables_and_is_idempotent(tmp_path: Path) -> None:
    """Lần chạy đầu áp mọi migration; lần sau không áp gì thêm."""
    db = tmp_path / "t.sqlite"
    applied = migrate(db)
    assert applied == [migration.version for migration in discover_migrations()]
    assert migrate(db) == []
    conn = connect(db)
    try:
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
        assert names >= EXPECTED_TABLES
        assert current_version(conn) == applied[-1]
    finally:
        conn.close()


def test_audit_log_rejects_update_and_delete(tmp_path: Path) -> None:
    """Trigger chặn sửa và xóa nhật ký audit."""
    db = tmp_path / "t.sqlite"
    migrate(db)
    conn = connect(db)
    try:
        with conn:
            conn.execute(
                "INSERT INTO audit_log (ts, actor, action, object_ref) VALUES (?, ?, ?, ?)",
                ("2026-01-01T00:00:00+00:00", "tester", "create", "cv:1"),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_log SET actor = 'x'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM audit_log")
    finally:
        conn.close()


def test_fts_matches_without_diacritics(tmp_path: Path) -> None:
    """FTS5 tìm được từ có dấu khi truy vấn không dấu."""
    db = tmp_path / "t.sqlite"
    migrate(db)
    conn = connect(db)
    try:
        with conn:
            conn.execute(
                "INSERT INTO doc_fts (doc_id, search_text) VALUES (?, ?)",
                ("cv1", "Kỹ sư phần mềm"),
            )
        rows = conn.execute("SELECT doc_id FROM doc_fts WHERE doc_fts MATCH 'phan mem'").fetchall()
        assert [row[0] for row in rows] == ["cv1"]
    finally:
        conn.close()

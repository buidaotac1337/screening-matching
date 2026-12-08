"""Hash nội dung bộ dữ liệu sinh ra, để kiểm tra "sinh lại từ seed cho cùng hash" (SPEC §8 M1).

File SQLite không giống nhau từng byte giữa hai lần ghi (trang, freelist), nên hash tính trên
**nội dung**: từng bảng đọc theo khóa chính, mỗi dòng ở dạng JSON chuẩn; cộng sha256 từng file
PDF/DOCX.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from typing import Final

from screening_matching.repro.hashing import canonical_json, sha256_file, sha256_json

# Bảng → biểu thức ORDER BY theo khóa chính.
HASHED_TABLES: Final = {
    "documents": "doc_id",
    "doc_text": "doc_id",
    "identity_vault": "doc_id",
    "jd_requirements": "jd_id",
    "gt_cv_profile": "cv_id",
    "gt_jd_requirements": "jd_id",
    "gt_pair_relevance": "jd_id, cv_id",
    "noise_manifest": "cv_id, noise_kind",
}


def table_digest(conn: sqlite3.Connection, table: str, order_by: str) -> str:
    """Hash nội dung một bảng.

    Args:
        conn: Kết nối.
        table: Tên bảng (lấy từ ``HASHED_TABLES``, không từ đầu vào người dùng).
        order_by: Cột khóa chính.

    Returns:
        sha256 hex.
    """
    digest = hashlib.sha256()
    cursor = conn.execute(f"SELECT * FROM {table} ORDER BY {order_by}")  # noqa: S608 -- tên bảng lấy từ hằng HASHED_TABLES
    for row in cursor:
        digest.update(canonical_json(list(row)).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def docs_digest(docs_dir: Path) -> str:
    """Hash mọi file trong thư mục tài liệu (tên + sha256), sắp theo tên.

    Args:
        docs_dir: Thư mục PDF/DOCX.

    Returns:
        sha256 hex (của danh sách rỗng nếu thư mục không tồn tại).
    """
    files = sorted(docs_dir.iterdir()) if docs_dir.is_dir() else []
    return sha256_json([[path.name, sha256_file(path)] for path in files if path.is_file()])


def dataset_digest(conn: sqlite3.Connection, docs_dir: Path) -> dict[str, str]:
    """Hash từng bảng, hash thư mục tài liệu và hash tổng.

    Args:
        conn: Kết nối.
        docs_dir: Thư mục PDF/DOCX.

    Returns:
        Ánh xạ tên → hash; khóa ``total`` là hash tổng.
    """
    parts = {table: table_digest(conn, table, order) for table, order in HASHED_TABLES.items()}
    parts["docs"] = docs_digest(docs_dir)
    parts["total"] = sha256_json(parts)
    return parts

"""Test chuẩn hóa ký hiệu kỹ năng IT trước FTS5."""

from __future__ import annotations

from pathlib import Path

import pytest

from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import ConfigError
from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import migrate
from screening_matching.text.symbol_tokens import build_symbol_tokens, load_symbol_tokens

TABLE = load_symbol_tokens(find_repo_root().configs / "skills" / "symbol_tokens.csv")
DOCS = {
    "cv_cpp": "Lập trình C++17 và C#, từng làm ASP.NET Core",
    "cv_c": "Lập trình nhúng bằng C, Linux",
    "cv_node": "Backend Node.js, CI/CD với GitLab",
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("C++ và C#", "cpp và csharp"),
        ("C/C++", "C/cpp"),
        ("C++17, .NET 8", "cpp 17, dotnet 8"),
        ("ASP.NET Core", "aspnet Core"),
        ("Node.js; Vue.js.", "nodejs; vuejs."),
        ("CI/CD", "cicd"),
    ],
)
def test_apply_rewrites_symbol_skills(text: str, expected: str) -> None:
    """Tên kỹ năng có ký hiệu được đổi thành token chữ-số."""
    assert TABLE.apply(text) == expected


def test_apply_leaves_lookalikes_untouched() -> None:
    """Không đổi khi ký hiệu dính vào một từ khác."""
    assert TABLE.apply("abc++ và Cx#") == "abc++ và Cx#"


def test_invalid_table_is_rejected() -> None:
    """Token có ký tự bị tokenizer cắt hoặc dạng bề mặt lặp đều bị từ chối."""
    with pytest.raises(ConfigError):
        build_symbol_tokens([("c++", "c++")])
    with pytest.raises(ConfigError):
        build_symbol_tokens([("C#", "csharp"), ("c#", "cs")])


def _search(db: Path, query: str) -> set[str]:
    """Chạy MATCH với truy vấn một cụm từ, trả tập doc_id."""
    conn = connect(db)
    try:
        rows = conn.execute(
            "SELECT doc_id FROM doc_fts WHERE doc_fts MATCH ?", (f'"{query}"',)
        ).fetchall()
    finally:
        conn.close()
    return {row[0] for row in rows}


def _index(db: Path, *, normalize: bool) -> None:
    """Tạo DB và index các CV mẫu, có hoặc không chuẩn hóa ký hiệu."""
    migrate(db)
    conn = connect(db)
    try:
        with conn:
            conn.executemany(
                "INSERT INTO doc_fts (doc_id, search_text) VALUES (?, ?)",
                [(doc, TABLE.apply(text) if normalize else text) for doc, text in DOCS.items()],
            )
    finally:
        conn.close()


def test_fts_without_normalization_confuses_c_and_cpp(tmp_path: Path) -> None:
    """Bẫy đã biết: không chuẩn hóa thì truy vấn C++ khớp cả CV chỉ có C."""
    db = tmp_path / "raw.sqlite"
    _index(db, normalize=False)
    assert _search(db, "C++") == {"cv_cpp", "cv_c"}


def test_fts_with_normalization_separates_skills(tmp_path: Path) -> None:
    """Chuẩn hóa ở cả index và truy vấn thì C++, C và Node.js tách bạch."""
    db = tmp_path / "norm.sqlite"
    _index(db, normalize=True)
    assert _search(db, TABLE.apply("C++")) == {"cv_cpp"}
    assert _search(db, TABLE.apply("C")) == {"cv_c"}
    assert _search(db, TABLE.apply("node.js")) == {"cv_node"}

"""Test cho ``tools.check_conventions``."""

from __future__ import annotations

from pathlib import Path

from tools.check_conventions import (
    PYPROJECT,
    check_file_length,
    check_js_reexports,
    check_python_init,
    load_config,
)


def test_load_config_reads_single_source_of_truth() -> None:
    """Giới hạn độ dài được đọc từ pyproject.toml và là số dương."""
    assert load_config(PYPROJECT).max_lines > 0


def test_file_length_flags_only_files_over_limit() -> None:
    """File dài hơn giới hạn bị báo, file đúng giới hạn thì không."""
    path = Path("module.py")
    assert check_file_length(path, "x = 1\n" * 3, max_lines=3) == []
    violations = check_file_length(path, "x = 1\n" * 4, max_lines=3)
    assert [v.code for v in violations] == ["FILE001"]


def test_file_length_ignores_docs_and_lock_files() -> None:
    """Tài liệu Markdown và lock file không chịu giới hạn độ dài."""
    long_text = "a\n" * 10
    assert check_file_length(Path("SPEC.md"), long_text, max_lines=3) == []
    assert check_file_length(Path("uv.lock"), long_text, max_lines=3) == []


def test_python_init_allows_docstring_only() -> None:
    """``__init__.py`` chỉ có docstring là hợp lệ."""
    assert check_python_init(Path("__init__.py"), '"""Package."""\n') == []


def test_python_init_rejects_reexports() -> None:
    """Mỗi câu import trong ``__init__.py`` là một vi phạm barrel."""
    text = '"""Package."""\nfrom pkg.a import f\nfrom pkg.b import g\n'
    violations = check_python_init(Path("__init__.py"), text)
    assert [(v.code, v.line) for v in violations] == [("BARREL001", 2), ("BARREL001", 3)]


def test_js_reexports_detected_with_line_numbers() -> None:
    """Các dạng re-export đều bị bắt, kèm số dòng đúng."""
    text = (
        "import { a } from './a';\n"
        "export * from './b';\n"
        "export { c,\n  d } from './c';\n"
        "export type { E } from './e';\n"
        "export const f = 1;\n"
    )
    violations = check_js_reexports(Path("index.ts"), text)
    assert [v.line for v in violations] == [2, 3, 5]


def test_js_reexports_ignores_python_files() -> None:
    """Luật re-export của TS/JS không áp dụng cho file Python."""
    assert check_js_reexports(Path("mod.py"), "export * from './x'\n") == []

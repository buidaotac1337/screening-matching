"""Kiểm tra các quy ước mã nguồn mà ruff và mypy không bao phủ.

Các luật:

* ``FILE001``: file mã nguồn hoặc cấu hình viết tay không được dài quá ``max_lines`` dòng.
  Giá trị giới hạn chỉ được khai báo ở ``pyproject.toml``, mục
  ``[tool.screening_matching.conventions]``.
* ``BARREL001``: ``__init__.py`` chỉ được chứa docstring, không import, không re-export.
* ``BARREL002``: file TS/JS không được re-export (``export ... from``).

Chạy: ``uv run python -m tools.check_conventions`` (hoặc ``uv run poe conventions``).
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.console import use_utf8_output

REPO_ROOT: Final = Path(__file__).resolve().parent.parent
PYPROJECT: Final = REPO_ROOT / "pyproject.toml"

# Mã nguồn và cấu hình viết tay chịu giới hạn độ dài; tài liệu (.md) thì không.
LENGTH_CHECKED_SUFFIXES: Final = frozenset(
    {
        ".py",
        ".pyi",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".css",
        ".scss",
        ".sql",
        ".sh",
        ".ps1",
        ".toml",
        ".yaml",
        ".yml",
    }
)
# File sinh tự động: độ dài không do người viết kiểm soát.
LENGTH_EXEMPT_NAMES: Final = frozenset({"uv.lock", "pnpm-lock.yaml", "package-lock.json"})
JS_SUFFIXES: Final = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})

# Bắt các dạng re-export: `export * from`, `export * as x from`, `export { a } from`,
# `export type { A } from`. Dùng `[ \t]*` thay vì `\s*` để số dòng báo lỗi chính xác.
REEXPORT_PATTERN: Final = re.compile(
    r"^[ \t]*export[ \t]+(?:type[ \t]+)?(?:\*(?:[ \t]+as[ \t]+\w+)?|\{[^}]*\})\s*from\s*['\"]",
    re.MULTILINE,
)


@dataclass(frozen=True, slots=True)
class Violation:
    """Một vi phạm quy ước tại một vị trí cụ thể.

    Attributes:
        path: Đường dẫn tuyệt đối tới file vi phạm.
        line: Số dòng (đếm từ 1) nơi vi phạm bắt đầu.
        code: Mã luật, ví dụ ``FILE001``.
        message: Mô tả ngắn và cách sửa.
    """

    path: Path
    line: int
    code: str
    message: str

    def render(self, root: Path) -> str:
        """Định dạng vi phạm thành một dòng ``path:line: CODE message``.

        Args:
            root: Thư mục gốc dùng để rút gọn đường dẫn.

        Returns:
            Chuỗi một dòng, đường dẫn dùng dấu ``/`` trên mọi hệ điều hành.
        """
        relative = self.path.relative_to(root).as_posix()
        return f"{relative}:{self.line}: {self.code} {self.message}"


@dataclass(frozen=True, slots=True)
class ConventionConfig:
    """Tham số của bộ kiểm tra, đọc từ ``pyproject.toml``.

    Attributes:
        max_lines: Số dòng tối đa cho một file chịu giới hạn độ dài.
    """

    max_lines: int


def load_config(pyproject: Path) -> ConventionConfig:
    """Đọc cấu hình quy ước từ ``pyproject.toml``.

    Args:
        pyproject: Đường dẫn tới ``pyproject.toml``.

    Returns:
        Cấu hình đã đọc.

    Raises:
        KeyError: Nếu thiếu mục ``[tool.screening_matching.conventions]``.
    """
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    section = data["tool"]["screening_matching"]["conventions"]
    return ConventionConfig(max_lines=int(section["max_lines"]))


def list_repo_files(root: Path) -> list[Path]:
    """Liệt kê file được git theo dõi hoặc chưa theo dõi nhưng không bị ignore.

    Args:
        root: Thư mục gốc của repo git.

    Returns:
        Danh sách đường dẫn tuyệt đối, đã sắp xếp, chỉ gồm file đang tồn tại.
    """
    # Lệnh và tham số cố định, không có đầu vào từ người dùng nên an toàn với subprocess.
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=True,
    )
    names = result.stdout.decode("utf-8").split("\0")
    return sorted(root / name for name in names if name and (root / name).is_file())


def check_file_length(path: Path, text: str, max_lines: int) -> list[Violation]:
    """Kiểm tra luật ``FILE001`` (độ dài file).

    Args:
        path: Đường dẫn file.
        text: Nội dung file.
        max_lines: Giới hạn số dòng.

    Returns:
        Danh sách vi phạm (rỗng nếu đạt).
    """
    if path.suffix not in LENGTH_CHECKED_SUFFIXES or path.name in LENGTH_EXEMPT_NAMES:
        return []
    count = len(text.splitlines())
    if count <= max_lines:
        return []
    message = f"{count} dòng, vượt giới hạn {max_lines}; hãy tách thành module nhỏ hơn"
    return [Violation(path, max_lines + 1, "FILE001", message)]


def check_python_init(path: Path, text: str) -> list[Violation]:
    """Kiểm tra luật ``BARREL001``: ``__init__.py`` chỉ chứa docstring.

    Args:
        path: Đường dẫn file.
        text: Nội dung file.

    Returns:
        Một vi phạm cho mỗi câu lệnh không phải docstring.
    """
    if path.name != "__init__.py":
        return []
    body = ast.parse(text, filename=str(path)).body
    if body and _is_docstring(body[0]):
        body = body[1:]
    message = "__init__.py chỉ được chứa docstring; hãy import trực tiếp từ module"
    return [Violation(path, node.lineno, "BARREL001", message) for node in body]


def check_js_reexports(path: Path, text: str) -> list[Violation]:
    """Kiểm tra luật ``BARREL002``: cấm re-export trong TS/JS.

    Args:
        path: Đường dẫn file.
        text: Nội dung file.

    Returns:
        Một vi phạm cho mỗi câu re-export.
    """
    if path.suffix not in JS_SUFFIXES:
        return []
    message = "cấm re-export (barrel); hãy import trực tiếp từ file định nghĩa"
    return [
        Violation(path, text.count("\n", 0, match.start()) + 1, "BARREL002", message)
        for match in REEXPORT_PATTERN.finditer(text)
    ]


def check_file(path: Path, config: ConventionConfig) -> list[Violation]:
    """Chạy mọi luật trên một file.

    Args:
        path: Đường dẫn file.
        config: Cấu hình quy ước.

    Returns:
        Danh sách vi phạm của file.
    """
    # Chỉ đọc các loại file có luật áp dụng, tránh đọc file nhị phân lớn.
    if path.suffix not in LENGTH_CHECKED_SUFFIXES:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return [Violation(path, 1, "FILE002", "không đọc được dưới dạng UTF-8")]
    return [
        *check_file_length(path, text, config.max_lines),
        *check_python_init(path, text),
        *check_js_reexports(path, text),
    ]


def run_checks(root: Path, config: ConventionConfig) -> list[Violation]:
    """Chạy mọi luật trên toàn bộ file của repo.

    Args:
        root: Thư mục gốc của repo.
        config: Cấu hình quy ước.

    Returns:
        Danh sách vi phạm, theo thứ tự đường dẫn.
    """
    return [violation for path in list_repo_files(root) for violation in check_file(path, config)]


def main() -> int:
    """Điểm vào dòng lệnh.

    Returns:
        ``0`` nếu không có vi phạm, ``1`` nếu có.
    """
    use_utf8_output()
    violations = run_checks(REPO_ROOT, load_config(PYPROJECT))
    for violation in violations:
        sys.stdout.write(violation.render(REPO_ROOT) + "\n")
    return 1 if violations else 0


def _is_docstring(node: ast.stmt) -> bool:
    """Cho biết câu lệnh có phải một chuỗi đứng riêng (docstring) hay không."""
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


if __name__ == "__main__":
    sys.exit(main())

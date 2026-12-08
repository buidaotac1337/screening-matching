"""Đường dẫn của repo và đường dẫn riêng từng máy (model, binary llama.cpp)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.typed_mapping import get_str

MODELS_DIR_ENV: Final = "SM_MODELS_DIR"
LLAMA_BIN_DIR_ENV: Final = "SM_LLAMA_BIN_DIR"
FONTS_DIR_ENV: Final = "SM_FONTS_DIR"


@dataclass(frozen=True, slots=True)
class RepoPaths:
    """Các đường dẫn cố định bên trong repo.

    Attributes:
        root: Thư mục gốc của repo (chứa ``pyproject.toml``).
    """

    root: Path

    @property
    def configs(self) -> Path:
        """Thư mục ``configs/``."""
        return self.root / "configs"

    @property
    def data(self) -> Path:
        """Thư mục ``data/`` (không commit)."""
        return self.root / "data"

    @property
    def results(self) -> Path:
        """Thư mục kết quả benchmark (không commit)."""
        return self.root / "benchmarks" / "results"


@dataclass(frozen=True, slots=True)
class LocalPaths:
    """Đường dẫn phụ thuộc máy, đọc từ ``configs/local.toml`` hoặc biến môi trường.

    Attributes:
        models_dir: Thư mục gốc chứa file GGUF.
        llama_bin_dir: Thư mục chứa binary llama.cpp.
    """

    models_dir: Path
    llama_bin_dir: Path


def find_repo_root(start: Path | None = None) -> RepoPaths:
    """Tìm thư mục gốc repo bằng cách đi ngược lên tới khi gặp ``pyproject.toml``.

    Args:
        start: Thư mục bắt đầu; mặc định là thư mục chứa module này.

    Returns:
        Đường dẫn repo.

    Raises:
        ConfigError: Nếu không tìm thấy ``pyproject.toml``.
    """
    current = (start or Path(__file__)).resolve()
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file():
            return RepoPaths(root=candidate)
    msg = f"không tìm thấy pyproject.toml phía trên {current}"
    raise ConfigError(msg)


def load_local_paths(repo: RepoPaths) -> LocalPaths:
    """Đọc đường dẫn riêng của máy.

    Biến môi trường ``SM_MODELS_DIR`` và ``SM_LLAMA_BIN_DIR`` được ưu tiên; nếu thiếu thì đọc
    ``configs/local.toml`` (tạo từ ``configs/local.example.toml``).

    Args:
        repo: Đường dẫn repo.

    Returns:
        Đường dẫn model và binary.

    Raises:
        ConfigError: Nếu không có cả biến môi trường lẫn ``configs/local.toml``.
    """
    models_env = os.environ.get(MODELS_DIR_ENV)
    bin_env = os.environ.get(LLAMA_BIN_DIR_ENV)
    if models_env and bin_env:
        return LocalPaths(models_dir=Path(models_env), llama_bin_dir=Path(bin_env))
    local_file = repo.configs / "local.toml"
    if not local_file.is_file():
        msg = "thiếu configs/local.toml; hãy sao chép từ configs/local.example.toml"
        raise ConfigError(msg)
    table = read_toml(local_file)
    return LocalPaths(
        models_dir=Path(models_env or get_str(table, "models_dir")),
        llama_bin_dir=Path(bin_env or get_str(table, "llama_bin_dir")),
    )


def load_fonts_dir(repo: RepoPaths) -> Path:
    """Thư mục font TTF dùng khi render PDF tổng hợp.

    Biến môi trường ``SM_FONTS_DIR`` được ưu tiên; nếu thiếu thì đọc khóa ``fonts_dir`` trong
    ``configs/local.toml``.

    Args:
        repo: Đường dẫn repo.

    Returns:
        Thư mục font.

    Raises:
        ConfigError: Nếu không có cả biến môi trường lẫn khóa ``fonts_dir``.
    """
    env = os.environ.get(FONTS_DIR_ENV)
    if env:
        return Path(env)
    local_file = repo.configs / "local.toml"
    if not local_file.is_file():
        msg = "thiếu configs/local.toml (khóa fonts_dir) hoặc biến môi trường SM_FONTS_DIR"
        raise ConfigError(msg)
    return Path(get_str(read_toml(local_file), "fonts_dir"))

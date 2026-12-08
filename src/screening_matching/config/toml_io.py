"""Đọc file TOML cấu hình."""

from __future__ import annotations

import tomllib
from pathlib import Path

from screening_matching.typed_mapping import Mapping


class ConfigError(ValueError):
    """Cấu hình thiếu, sai đường dẫn hoặc sai giá trị."""


def read_toml(path: Path) -> Mapping:
    """Đọc một file TOML.

    Args:
        path: Đường dẫn file.

    Returns:
        Bảng gốc của file.

    Raises:
        ConfigError: Nếu file không tồn tại.
    """
    if not path.is_file():
        msg = f"không tìm thấy file cấu hình: {path}"
        raise ConfigError(msg)
    return tomllib.loads(path.read_text(encoding="utf-8"))

"""Định vị và chạy các binary của llama.cpp."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError

# Thời gian tối đa cho các lệnh truy vấn nhanh như --version, --list-devices.
QUERY_TIMEOUT_S: Final = 60.0


@dataclass(frozen=True, slots=True)
class LlamaBinaries:
    """Các file thực thi llama.cpp trong một thư mục build.

    Attributes:
        bin_dir: Thư mục chứa binary.
    """

    bin_dir: Path

    def tool(self, name: str) -> Path:
        """Đường dẫn tới một công cụ, tự thêm ``.exe`` trên Windows.

        Args:
            name: Tên công cụ, ví dụ ``llama-server``.

        Returns:
            Đường dẫn file thực thi.

        Raises:
            ConfigError: Nếu file không tồn tại.
        """
        suffix = ".exe" if sys.platform == "win32" else ""
        path = self.bin_dir / f"{name}{suffix}"
        if not path.is_file():
            msg = f"không tìm thấy {path}; kiểm tra llama_bin_dir trong configs/local.toml"
            raise ConfigError(msg)
        return path

    @property
    def server(self) -> Path:
        """Đường dẫn ``llama-server``."""
        return self.tool("llama-server")

    @property
    def batched_bench(self) -> Path:
        """Đường dẫn ``llama-batched-bench``."""
        return self.tool("llama-batched-bench")


def run_tool(argv: list[str], *, timeout_s: float = QUERY_TIMEOUT_S) -> str:
    """Chạy một lệnh và trả về stdout cộng stderr.

    llama.cpp in thông tin phiên bản và thiết bị ra stderr, nên hai luồng được gộp lại.

    Args:
        argv: Lệnh và tham số; phần tử đầu là đường dẫn binary đã kiểm tra.
        timeout_s: Thời gian chờ tối đa (giây).

    Returns:
        Nội dung output dạng văn bản.

    Raises:
        subprocess.CalledProcessError: Nếu lệnh trả mã lỗi.
    """
    # argv do code dựng từ cấu hình đã kiểm tra, không lấy từ người dùng.
    completed = subprocess.run(  # noqa: S603
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=True,
    )
    return completed.stdout + completed.stderr

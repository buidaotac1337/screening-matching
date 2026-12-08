"""Khởi động và dừng tiến trình ``llama-server`` cục bộ."""

from __future__ import annotations

import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import IO, Final, Protocol, Self

from screening_matching.config.runtime import RuntimeProfile
from screening_matching.llm.binaries import LlamaBinaries
from screening_matching.llm.http import HttpError, get_status

HOST: Final = "127.0.0.1"
POLL_INTERVAL_S: Final = 0.5
STOP_TIMEOUT_S: Final = 20.0
LOG_TAIL_CHARS: Final = 2000


class ServerStartError(RuntimeError):
    """Server không sẵn sàng trong thời gian chờ hoặc thoát sớm (thường do thiếu VRAM)."""


class Launchable(Protocol):
    """Cấu hình khởi động một llama-server (sinh text hoặc embedding)."""

    @property
    def log_path(self) -> Path:
        """File ghi log của server."""
        ...

    @property
    def ready_timeout_s(self) -> float:
        """Thời gian chờ nạp model tối đa."""
        ...

    def argv(self, binaries: LlamaBinaries, port: int) -> list[str]:
        """Dòng lệnh khởi động ở cổng ``port``."""
        ...


@dataclass(frozen=True, slots=True)
class ServerLaunch:
    """Tham số khởi động một server.

    Attributes:
        model_path: File GGUF.
        device: Thiết bị offload, ví dụ ``Vulkan0``.
        profile: Chế độ chạy (số slot, context, KV cache...).
        seed: Seed mặc định của server.
        log_path: File ghi log của server.
        ready_timeout_s: Thời gian chờ nạp model tối đa.
    """

    model_path: Path
    device: str
    profile: RuntimeProfile
    seed: int
    log_path: Path
    ready_timeout_s: float = 300.0

    def argv(self, binaries: LlamaBinaries, port: int) -> list[str]:
        """Dòng lệnh khởi động server sinh text.

        Args:
            binaries: Binary llama.cpp.
            port: Cổng.

        Returns:
            Tham số dòng lệnh.
        """
        return build_server_argv(binaries, self, port)


def build_server_argv(binaries: LlamaBinaries, launch: ServerLaunch, port: int) -> list[str]:
    """Dựng dòng lệnh ``llama-server`` từ cấu hình.

    Thinking luôn tắt (``--reasoning off``) vì pipeline chỉ cần JSON; mỗi slot có context riêng
    (``--no-kv-unified``) để số slot quyết định đúng lượng KV cache được cấp.

    Args:
        binaries: Binary llama.cpp.
        launch: Tham số khởi động.
        port: Cổng lắng nghe.

    Returns:
        Danh sách tham số dòng lệnh.
    """
    profile = launch.profile
    return [
        str(binaries.server),
        *("--model", str(launch.model_path)),
        *("--host", HOST, "--port", str(port)),
        *("--device", launch.device, "--n-gpu-layers", str(profile.n_gpu_layers)),
        *("--ctx-size", str(profile.total_ctx), "--parallel", str(profile.n_parallel)),
        "--no-kv-unified",
        *("--batch-size", str(profile.n_batch), "--ubatch-size", str(profile.n_ubatch)),
        *("--flash-attn", profile.flash_attn),
        *("--cache-type-k", profile.cache_type_k, "--cache-type-v", profile.cache_type_v),
        "--cache-prompt" if profile.cache_prompt else "--no-cache-prompt",
        *("--reasoning", "off", "--seed", str(launch.seed)),
        "--no-webui",
    ]


def find_free_port() -> int:
    """Xin hệ điều hành một cổng TCP còn trống trên localhost.

    Returns:
        Số cổng.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((HOST, 0))
        return int(sock.getsockname()[1])


class LlamaServer:
    """Context manager chạy một ``llama-server`` và dừng nó khi thoát.

    Ví dụ::

        with LlamaServer(binaries, launch) as server:
            chat(server.base_url, request)
    """

    def __init__(self, binaries: LlamaBinaries, launch: Launchable) -> None:
        """Lưu cấu hình; chưa khởi động tiến trình.

        Args:
            binaries: Binary llama.cpp.
            launch: Tham số khởi động.
        """
        self._binaries = binaries
        self._launch = launch
        self._port = find_free_port()
        self._process: subprocess.Popen[bytes] | None = None
        self._log: IO[bytes] | None = None

    @property
    def base_url(self) -> str:
        """Địa chỉ gốc của server, ví dụ ``http://127.0.0.1:51234``."""
        return f"http://{HOST}:{self._port}"

    @property
    def pid(self) -> int:
        """Mã tiến trình của server đang chạy.

        Raises:
            ServerStartError: Nếu server chưa khởi động.
        """
        if self._process is None:
            msg = "server chưa khởi động"
            raise ServerStartError(msg)
        return self._process.pid

    def __enter__(self) -> Self:
        """Khởi động server và chờ tới khi ``/health`` trả 200."""
        argv = self._launch.argv(self._binaries, self._port)
        self._launch.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = self._launch.log_path.open("wb")
        # argv dựng từ cấu hình đã kiểm tra; binary nằm trong thư mục cấu hình của dự án.
        self._process = subprocess.Popen(argv, stdout=self._log, stderr=subprocess.STDOUT)  # noqa: S603
        try:
            self._wait_until_ready()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Dừng server khi rời khối ``with``."""
        self.stop()

    def stop(self) -> None:
        """Dừng tiến trình (terminate, rồi kill nếu quá thời gian) và đóng file log."""
        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        if self._log is not None:
            self._log.close()
            self._log = None

    def _wait_until_ready(self) -> None:
        """Thăm dò ``/health`` cho tới khi sẵn sàng, thoát sớm hoặc hết giờ."""
        deadline = time.monotonic() + self._launch.ready_timeout_s
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                msg = f"llama-server thoát sớm (mã {self._process.returncode}): {self._log_tail()}"
                raise ServerStartError(msg)
            try:
                if get_status(f"{self.base_url}/health", timeout_s=5.0) == 200:  # noqa: PLR2004
                    return
            except HttpError:
                pass  # server chưa mở cổng; thử lại
            time.sleep(POLL_INTERVAL_S)
        msg = f"llama-server chưa sẵn sàng sau {self._launch.ready_timeout_s}s"
        raise ServerStartError(msg)

    def _log_tail(self) -> str:
        """Đoạn cuối file log để đưa vào thông báo lỗi."""
        if self._log is not None:
            self._log.flush()
        text = self._launch.log_path.read_text(encoding="utf-8", errors="replace")
        return text[-LOG_TAIL_CHARS:]

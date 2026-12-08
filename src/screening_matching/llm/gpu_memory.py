"""Đọc VRAM đang dùng qua bộ đếm hiệu năng GPU của Windows.

Bản build Vulkan của llama.cpp báo "free" ở ``--list-devices`` là con số tĩnh, không đổi khi đã
nạp model, nên không dùng được để đo. Bộ đếm ``GPU Adapter Memory`` / ``GPU Process Memory``
của Windows phản ánh bộ nhớ dedicated thực sự đã cấp phát.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Final

MIB: Final = 1024 * 1024
PROBE_TIMEOUT_S: Final = 60.0
COUNTERS: Final = (
    r"'\GPU Adapter Memory(*)\Dedicated Usage'",
    r"'\GPU Process Memory(*)\Dedicated Usage'",
)
ADAPTER_PATH: Final = re.compile(r"gpu adapter memory\((?P<inst>[^)]+)\)", re.IGNORECASE)
PROCESS_PATH: Final = re.compile(r"gpu process memory\(pid_(?P<pid>\d+)_", re.IGNORECASE)


class GpuMemoryProbeError(RuntimeError):
    """Không đọc được bộ đếm bộ nhớ GPU."""


@dataclass(frozen=True, slots=True)
class GpuMemorySnapshot:
    """Bộ nhớ dedicated tại một thời điểm.

    Attributes:
        adapters: Bộ nhớ dùng theo adapter (MiB).
        processes: Bộ nhớ dùng theo PID, cộng mọi adapter (MiB).
    """

    adapters: dict[str, int]
    processes: dict[int, int]

    @property
    def adapter_mib(self) -> int:
        """Bộ nhớ đang dùng của adapter bận nhất, tức GPU rời (MiB)."""
        return max(self.adapters.values(), default=0)

    def process_mib(self, pid: int) -> int:
        """Bộ nhớ một tiến trình đang giữ (MiB); ``0`` nếu không có.

        Args:
            pid: Mã tiến trình.

        Returns:
            Bộ nhớ dedicated của tiến trình.
        """
        return self.processes.get(pid, 0)


def parse_counter_samples(text: str) -> GpuMemorySnapshot:
    """Đọc output JSON của ``Get-Counter ... | Select-Object Path,CookedValue``.

    Args:
        text: JSON là một object hoặc một danh sách object có ``Path`` và ``CookedValue`` (byte).

    Returns:
        Ảnh chụp bộ nhớ.

    Raises:
        GpuMemoryProbeError: Nếu output không đúng dạng.
    """
    try:
        data: object = json.loads(text)
    except ValueError as error:
        msg = "output bộ đếm GPU không phải JSON"
        raise GpuMemoryProbeError(msg) from error
    rows = data if isinstance(data, list) else [data]
    adapters: dict[str, int] = {}
    processes: dict[int, int] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        path, value = row.get("Path"), row.get("CookedValue")
        if not isinstance(path, str) or not isinstance(value, int | float):
            continue
        mib = round(value / MIB)
        if (adapter := ADAPTER_PATH.search(path)) is not None:
            adapters[adapter["inst"]] = adapters.get(adapter["inst"], 0) + mib
        elif (process := PROCESS_PATH.search(path)) is not None:
            pid = int(process["pid"])
            processes[pid] = processes.get(pid, 0) + mib
    if not adapters:
        msg = "không thấy bộ đếm GPU Adapter Memory"
        raise GpuMemoryProbeError(msg)
    return GpuMemorySnapshot(adapters=adapters, processes=processes)


def probe_gpu_memory() -> GpuMemorySnapshot:
    """Đọc bộ đếm GPU hiện tại (chỉ Windows).

    Returns:
        Ảnh chụp bộ nhớ.

    Raises:
        GpuMemoryProbeError: Nếu không phải Windows hoặc không chạy được PowerShell.
    """
    shell = shutil.which("powershell")
    if sys.platform != "win32" or shell is None:
        msg = "đo VRAM qua bộ đếm hiệu năng chỉ hỗ trợ Windows"
        raise GpuMemoryProbeError(msg)
    script = (
        f"(Get-Counter {','.join(COUNTERS)}).CounterSamples"
        " | Select-Object Path,CookedValue | ConvertTo-Json -Compress"
    )
    try:
        # Lệnh cố định do code dựng, không lấy từ đầu vào.
        completed = subprocess.run(  # noqa: S603
            [shell, "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_S,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
        msg = f"không đọc được bộ đếm GPU: {error}"
        raise GpuMemoryProbeError(msg) from error
    return parse_counter_samples(completed.stdout)

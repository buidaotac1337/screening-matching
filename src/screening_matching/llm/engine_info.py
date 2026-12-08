"""Thăm dò phiên bản llama.cpp và thiết bị GPU mà nó nhìn thấy."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from screening_matching.llm.binaries import LlamaBinaries, run_tool

VERSION_PATTERN: Final = re.compile(r"build (?P<build>\d+), commit (?P<commit>[0-9a-f]+)")
# Ví dụ: "  Vulkan0: AMD Radeon RX 9060 XT (16304 MiB, 15419 MiB free)"
DEVICE_PATTERN: Final = re.compile(
    r"^\s*(?P<name>[A-Za-z]+\d+): (?P<desc>.+?) \((?P<total>\d+) MiB, (?P<free>\d+) MiB free\)",
    re.MULTILINE,
)


class EngineProbeError(RuntimeError):
    """Không đọc được thông tin từ output của llama.cpp."""


@dataclass(frozen=True, slots=True)
class EngineVersion:
    """Phiên bản build của llama.cpp.

    Attributes:
        build: Số build.
        commit: Commit rút gọn.
    """

    build: int
    commit: str


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Một thiết bị offload mà llama.cpp liệt kê.

    Attributes:
        name: Tên thiết bị trong llama.cpp, ví dụ ``Vulkan0``.
        description: Tên phần cứng.
        total_mib: Tổng bộ nhớ (MiB).
        free_mib: Bộ nhớ còn trống tại thời điểm truy vấn (MiB).
    """

    name: str
    description: str
    total_mib: int
    free_mib: int


def parse_engine_version(text: str) -> EngineVersion:
    """Đọc số build và commit từ output ``--version``.

    Args:
        text: Output của ``llama-server --version``.

    Returns:
        Phiên bản engine.

    Raises:
        EngineProbeError: Nếu không tìm thấy thông tin phiên bản.
    """
    match = VERSION_PATTERN.search(text)
    if match is None:
        msg = "không đọc được phiên bản từ output --version"
        raise EngineProbeError(msg)
    return EngineVersion(build=int(match["build"]), commit=match["commit"])


def parse_devices(text: str) -> list[DeviceInfo]:
    """Đọc danh sách thiết bị từ output ``--list-devices``.

    Args:
        text: Output của ``llama-server --list-devices``.

    Returns:
        Danh sách thiết bị theo thứ tự xuất hiện.
    """
    return [
        DeviceInfo(
            name=match["name"],
            description=match["desc"],
            total_mib=int(match["total"]),
            free_mib=int(match["free"]),
        )
        for match in DEVICE_PATTERN.finditer(text)
    ]


def probe_engine(binaries: LlamaBinaries) -> EngineVersion:
    """Chạy ``llama-server --version`` và đọc phiên bản.

    Args:
        binaries: Thư mục binary llama.cpp.

    Returns:
        Phiên bản engine.
    """
    return parse_engine_version(run_tool([str(binaries.server), "--version"]))


def probe_device(binaries: LlamaBinaries, device_name: str) -> DeviceInfo:
    """Lấy thông tin hiện tại của một thiết bị (gồm bộ nhớ còn trống).

    Args:
        binaries: Thư mục binary llama.cpp.
        device_name: Tên thiết bị, ví dụ ``Vulkan0``.

    Returns:
        Thông tin thiết bị.

    Raises:
        EngineProbeError: Nếu llama.cpp không liệt kê thiết bị này.
    """
    devices = parse_devices(run_tool([str(binaries.server), "--list-devices"]))
    for device in devices:
        if device.name == device_name:
            return device
    msg = f"llama.cpp không thấy thiết bị {device_name}"
    raise EngineProbeError(msg)

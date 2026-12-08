"""Test đọc bộ đếm bộ nhớ GPU của Windows."""

from __future__ import annotations

import json

import pytest

from screening_matching.llm.gpu_memory import GpuMemoryProbeError, parse_counter_samples

MIB = 1024 * 1024


def test_parse_sums_process_instances_and_picks_busiest_adapter() -> None:
    """Một PID có nhiều instance được cộng lại; adapter bận nhất là GPU rời."""
    samples = [
        {
            "Path": r"\host\gpu adapter memory(luid_0x0_0xf4a7_phys_0)\dedicated usage",
            "CookedValue": 3500 * MIB,
        },
        {
            "Path": r"\host\gpu adapter memory(luid_0x0_0x1138_phys_0)\dedicated usage",
            "CookedValue": 0,
        },
        {
            "Path": r"\host\gpu process memory(pid_42_luid_0x0_0xf4a7_phys_0)\dedicated usage",
            "CookedValue": 2000 * MIB,
        },
        {
            "Path": r"\host\gpu process memory(pid_42_luid_0x0_0x1138_phys_0)\dedicated usage",
            "CookedValue": 10 * MIB,
        },
    ]
    snapshot = parse_counter_samples(json.dumps(samples))
    assert snapshot.adapter_mib == 3500
    assert snapshot.process_mib(42) == 2010
    assert snapshot.process_mib(7) == 0


def test_parse_rejects_output_without_adapters() -> None:
    """Output không có bộ đếm adapter hoặc không phải JSON bị từ chối."""
    with pytest.raises(GpuMemoryProbeError):
        parse_counter_samples("[]")
    with pytest.raises(GpuMemoryProbeError):
        parse_counter_samples("not json")

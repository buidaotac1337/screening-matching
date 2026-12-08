"""Test phần thuần của gói ``screening_matching.llm``: đọc output, dựng lệnh, payload."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from screening_matching.config.paths import find_repo_root
from screening_matching.config.runtime import load_runtime
from screening_matching.llm.binaries import LlamaBinaries
from screening_matching.llm.client import ChatRequest, build_payload, parse_chat_response
from screening_matching.llm.engine_info import (
    EngineProbeError,
    parse_devices,
    parse_engine_version,
)
from screening_matching.llm.server import ServerLaunch, build_server_argv

RUNTIME = load_runtime(find_repo_root().configs / "runtime.toml")
DEVICES_OUTPUT = """Available devices:
  Vulkan0: AMD Radeon RX 9060 XT (16304 MiB, 15419 MiB free)
  Vulkan1: Intel(R) UHD Graphics (8000 MiB, 7900 MiB free)
"""


def test_parse_engine_version_reads_build_and_commit() -> None:
    """Đọc được build và commit từ output ``--version``."""
    version = parse_engine_version(
        "version: 12633 (9c10c94e1)\nbuilt with ... build 12633, commit 9c10c94e1"
    )
    assert (version.build, version.commit) == (12633, "9c10c94e1")
    with pytest.raises(EngineProbeError):
        parse_engine_version("no version here")


def test_parse_devices_reads_every_device() -> None:
    """Mọi thiết bị được đọc, kể cả tên có dấu ngoặc."""
    devices = parse_devices(DEVICES_OUTPUT)
    assert [d.name for d in devices] == ["Vulkan0", "Vulkan1"]
    assert devices[0].total_mib == 16304
    assert devices[0].free_mib == 15419
    assert devices[1].description == "Intel(R) UHD Graphics"


def test_server_argv_pins_device_and_slots(tmp_path: Path) -> None:
    """Lệnh server ghim thiết bị, tắt thinking và cấp context theo số slot."""
    suffix = ".exe" if sys.platform == "win32" else ""
    (tmp_path / f"llama-server{suffix}").write_bytes(b"")
    profile = RUNTIME.profile("throughput").with_overrides(n_parallel=4, ctx_per_slot=1000)
    launch = ServerLaunch(
        model_path=Path("m.gguf"),
        device="Vulkan0",
        profile=profile,
        seed=7,
        log_path=Path("log.txt"),
    )
    argv = build_server_argv(LlamaBinaries(tmp_path), launch, port=9000)
    joined = " ".join(argv)
    assert "--device Vulkan0" in joined
    assert "--ctx-size 4000 --parallel 4" in joined
    assert "--reasoning off" in joined
    assert "--no-kv-unified" in argv


def _request(*, schema: dict[str, object] | None) -> ChatRequest:
    """Yêu cầu mẫu."""
    return ChatRequest(
        system="sys", user="cv", sampling=RUNTIME.sampling, json_schema=schema, cache_prompt=True
    )


def test_payload_adds_response_format_only_with_schema() -> None:
    """Grammar chỉ bật khi có schema; system luôn đứng trước user."""
    plain = build_payload(_request(schema=None))
    assert "response_format" not in plain
    constrained = build_payload(_request(schema={"type": "object"}))
    assert isinstance(constrained["response_format"], dict)
    messages = plain["messages"]
    assert isinstance(messages, list)
    assert [m["role"] for m in messages] == ["system", "user"]


def test_parse_chat_response_reads_timings_and_truncation() -> None:
    """Đọc nội dung, thời gian và nhận biết output bị cắt."""
    data: dict[str, object] = {
        "choices": [{"message": {"content": "{}"}, "finish_reason": "length"}],
        "timings": {
            "prompt_n": 100,
            "prompt_ms": 50.0,
            "predicted_n": 20,
            "predicted_ms": 400.0,
            "cache_n": 300,
        },
    }
    result = parse_chat_response(data, wall_ms=500.0)
    assert result.truncated
    assert result.timings.decode_ms_per_token == 20.0
    assert result.timings.cache_hit_rate == 0.75

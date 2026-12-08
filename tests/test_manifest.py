"""Test cho ``screening_matching.repro.manifest``."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from screening_matching.config.models import load_models
from screening_matching.config.paths import find_repo_root
from screening_matching.config.runtime import load_runtime
from screening_matching.llm.engine_info import DeviceInfo, EngineVersion
from screening_matching.repro.environment import GitInfo, HostInfo
from screening_matching.repro.manifest import (
    ManifestInputs,
    build_manifest,
    hash_config_files,
    manifest_hash,
)

REPO = find_repo_root()
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)


def _inputs() -> ManifestInputs:
    """Dựng đầu vào manifest cố định từ cấu hình thật."""
    runtime = load_runtime(REPO.configs / "runtime.toml")
    model = next(iter(load_models(REPO.configs / "models.toml").values()))
    return ManifestInputs(
        engine_pin=runtime.engine,
        engine_version=EngineVersion(build=runtime.engine.build, commit=runtime.engine.commit),
        device=DeviceInfo(name="Vulkan0", description="GPU", total_mib=16000, free_mib=15000),
        profile=runtime.profile("audit"),
        sampling=runtime.sampling,
        model=model,
        model_check=None,
        config_hashes={"runtime.toml": "0" * 64},
        host=HostInfo(os="test", python="3.12", sqlite="3"),
        git=GitInfo(sha="abc", dirty=False),
    )


def test_run_id_has_time_profile_and_hash_prefix() -> None:
    """``run_id`` gồm thời điểm, chế độ chạy và 8 ký tự đầu của hash."""
    manifest = build_manifest(_inputs(), now=NOW)
    run_id = str(manifest["run_id"])
    assert run_id.startswith("20260102T030405Z-audit-")
    assert run_id.endswith(manifest_hash(manifest)[:8])


def test_hash_ignores_time_but_tracks_config() -> None:
    """Đổi thời điểm không đổi hash; đổi cấu hình thì đổi hash."""
    inputs = _inputs()
    first = build_manifest(inputs, now=NOW)
    later = build_manifest(inputs, now=NOW.replace(year=2027))
    assert manifest_hash(first) == manifest_hash(later)
    other = replace(inputs, config_hashes={"runtime.toml": "1" * 64})
    assert manifest_hash(build_manifest(other, now=NOW)) != manifest_hash(first)


def test_engine_pin_mismatch_is_recorded() -> None:
    """Build thực tế khác bản ghim được ghi lại trong manifest."""
    inputs = replace(_inputs(), engine_version=EngineVersion(build=1, commit="dead"))
    engine = build_manifest(inputs, now=NOW)["engine"]
    assert isinstance(engine, dict)
    assert engine["matches_pin"] is False


def test_config_hashes_skip_machine_local_files(tmp_path: Path) -> None:
    """File riêng của máy và manifest sinh ra không được băm."""
    (tmp_path / "runtime.toml").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "local.toml").write_text("models_dir = 'x'\n", encoding="utf-8")
    (tmp_path / "manifest.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "p.txt").write_text("hi\n", encoding="utf-8")
    assert sorted(hash_config_files(tmp_path)) == ["prompts/p.txt", "runtime.toml"]

"""Dựng manifest cho một lần chạy và tính ``manifest_hash`` (SPEC §4I)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from screening_matching.config.models import ModelSpec
from screening_matching.config.runtime import EnginePin, RuntimeProfile, SamplingParams
from screening_matching.llm.engine_info import DeviceInfo, EngineVersion
from screening_matching.repro.environment import GitInfo, HostInfo
from screening_matching.repro.hashing import sha256_file, sha256_json
from screening_matching.repro.model_check import ModelCheck

# File trong configs/ không đưa vào hash: cấu hình riêng của máy và chính manifest sinh ra.
UNHASHED_CONFIG_FILES: Final = frozenset({"local.toml", "local.example.toml", "manifest.json"})
# Khóa thay đổi theo từng lần chạy, không thuộc danh tính cấu hình.
VOLATILE_KEYS: Final = frozenset({"run_id", "created_at"})


@dataclass(frozen=True, slots=True)
class ManifestInputs:
    """Mọi thông tin cần để dựng manifest.

    Attributes:
        engine_pin: Bản build được ghim trong ``runtime.toml``.
        engine_version: Bản build thực tế đọc từ binary.
        device: Thiết bị GPU được dùng.
        profile: Chế độ chạy.
        sampling: Tham số sampling.
        model: Model được dùng.
        model_check: Kết quả kiểm tra sha256 của file model, nếu đã kiểm tra.
        config_hashes: Hash từng file cấu hình (từ ``hash_config_files``).
        host: Thông tin máy.
        git: Trạng thái mã nguồn.
    """

    engine_pin: EnginePin
    engine_version: EngineVersion
    device: DeviceInfo
    profile: RuntimeProfile
    sampling: SamplingParams
    model: ModelSpec
    model_check: ModelCheck | None
    config_hashes: dict[str, str]
    host: HostInfo
    git: GitInfo


def hash_config_files(configs_dir: Path) -> dict[str, str]:
    """Băm mọi file cấu hình được commit trong ``configs/``.

    Args:
        configs_dir: Thư mục ``configs/``.

    Returns:
        Ánh xạ đường dẫn tương đối (dấu ``/``) → sha256, sắp xếp theo đường dẫn.
    """
    files = sorted(
        path
        for path in configs_dir.rglob("*")
        if path.is_file() and path.name not in UNHASHED_CONFIG_FILES
    )
    return {path.relative_to(configs_dir).as_posix(): sha256_file(path) for path in files}


def build_manifest(inputs: ManifestInputs, *, now: datetime | None = None) -> dict[str, object]:
    """Dựng manifest dạng dict, sẵn sàng ghi JSON.

    Args:
        inputs: Thông tin đầu vào.
        now: Thời điểm tạo (để test cố định); mặc định là hiện tại theo UTC.

    Returns:
        Manifest gồm ``run_id``, ``created_at`` và các mục cấu hình.
    """
    created = (now or datetime.now(tz=UTC)).replace(microsecond=0)
    body = _manifest_body(inputs)
    run_id = f"{created:%Y%m%dT%H%M%SZ}-{inputs.profile.name}-{manifest_hash(body)[:8]}"
    return {"run_id": run_id, "created_at": created.isoformat(), **body}


def manifest_hash(manifest: dict[str, object]) -> str:
    """Hash danh tính cấu hình của manifest, bỏ qua các khóa thay đổi theo lần chạy.

    Args:
        manifest: Manifest (có hoặc không có ``run_id``/``created_at``).

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return sha256_json({k: v for k, v in manifest.items() if k not in VOLATILE_KEYS})


def write_manifest(path: Path, manifest: dict[str, object]) -> None:
    """Ghi manifest ra file JSON (UTF-8, thụt lề 2, có ``manifest_hash``).

    Args:
        path: File đích.
        manifest: Manifest đã dựng.
    """
    payload = {**manifest, "manifest_hash": manifest_hash(manifest)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _manifest_body(inputs: ManifestInputs) -> dict[str, object]:
    """Phần manifest không phụ thuộc thời điểm chạy."""
    pin, version = inputs.engine_pin, inputs.engine_version
    check = inputs.model_check
    return {
        "mode": inputs.profile.name,
        "engine": {
            "name": "llama.cpp",
            "build": version.build,
            "commit": version.commit,
            "pinned_build": pin.build,
            "matches_pin": version.build == pin.build and version.commit == pin.commit,
            "backend": pin.backend,
            "device": asdict(inputs.device) | {"free_mib": None},
        },
        "runtime": asdict(inputs.profile),
        "model": {
            "id": inputs.model.model_id,
            "repo": inputs.model.repo,
            "revision": inputs.model.revision,
            "quant": inputs.model.quant,
            "sha256": inputs.model.sha256,
            "verified": None if check is None else check.matches_pin,
        },
        "sampling": asdict(inputs.sampling),
        "configs": inputs.config_hashes,
        "host": asdict(inputs.host),
        "code": asdict(inputs.git),
    }

"""Kiểm tra các file cấu hình thật trong ``configs/`` đọc được và nhất quán."""

from __future__ import annotations

import json

from benchmarks.capacity.plan import load_plan
from screening_matching.config.models import load_models
from screening_matching.config.paths import find_repo_root
from screening_matching.config.runtime import load_runtime

REPO = find_repo_root()


def test_runtime_has_audit_and_throughput_profiles() -> None:
    """``runtime.toml`` có hai chế độ chạy và sampling greedy có seed."""
    runtime = load_runtime(REPO.configs / "runtime.toml")
    assert {"audit", "throughput"} <= set(runtime.profiles)
    assert runtime.profile("audit").n_parallel == 1
    assert runtime.sampling.top_k == 1


def test_profile_override_changes_only_requested_fields() -> None:
    """Override số slot giữ nguyên các trường khác và cập nhật tổng context."""
    profile = load_runtime(REPO.configs / "runtime.toml").profile("throughput")
    changed = profile.with_overrides(n_parallel=8, ctx_per_slot=1000)
    assert changed.total_ctx == 8000
    assert changed.cache_type_k == profile.cache_type_k


def test_models_are_pinned_with_sha256() -> None:
    """Mọi model có revision và sha256 dạng hex 64 ký tự."""
    models = load_models(REPO.configs / "models.toml")
    assert models
    for spec in models.values():
        assert len(spec.sha256) == 64
        assert spec.revision


def test_capacity_plan_references_known_models_and_files() -> None:
    """Kế hoạch đo chỉ nhắc tới model đã ghim và file có thật."""
    plan = load_plan(REPO.configs / "capacity.toml")
    known = set(load_models(REPO.configs / "models.toml"))
    for models in (plan.batched.models, plan.vram.models, plan.extraction.models):
        assert set(models) <= known
    for relative in (plan.extraction.prompt, plan.extraction.schema):
        assert (REPO.root / relative).is_file()
    assert 0 < plan.budget.near_max_fraction <= 1


def test_ir_schema_is_valid_json_object() -> None:
    """Schema IR là JSON hợp lệ có danh sách khóa bắt buộc."""
    schema = json.loads((REPO.configs / "ir_schema.json").read_text(encoding="utf-8"))
    assert schema["type"] == "object"
    assert schema["required"]

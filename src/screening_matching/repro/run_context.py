"""Gom cấu hình cần cho một lần chạy và dựng manifest từ đó."""

from __future__ import annotations

from dataclasses import dataclass

from screening_matching.config.models import ModelSpec, get_model, load_models
from screening_matching.config.paths import LocalPaths, RepoPaths, find_repo_root, load_local_paths
from screening_matching.config.runtime import RuntimeConfig, RuntimeProfile, load_runtime
from screening_matching.llm.binaries import LlamaBinaries
from screening_matching.llm.engine_info import probe_device, probe_engine
from screening_matching.repro.environment import probe_git, probe_host
from screening_matching.repro.manifest import ManifestInputs, build_manifest, hash_config_files
from screening_matching.repro.model_check import ModelCheck, require_verified


@dataclass(frozen=True, slots=True)
class RunContext:
    """Cấu hình đã đọc cho một lần chạy.

    Attributes:
        repo: Đường dẫn repo.
        local: Đường dẫn riêng của máy.
        binaries: Binary llama.cpp.
        runtime: Cấu hình engine, chế độ chạy và sampling.
        models: Danh mục model.
    """

    repo: RepoPaths
    local: LocalPaths
    binaries: LlamaBinaries
    runtime: RuntimeConfig
    models: dict[str, ModelSpec]

    def model(self, model_id: str) -> ModelSpec:
        """Lấy model theo id.

        Args:
            model_id: Id trong ``models.toml``.

        Returns:
            Model tương ứng.
        """
        return get_model(self.models, model_id)


def load_run_context() -> RunContext:
    """Đọc toàn bộ cấu hình từ repo hiện tại.

    Returns:
        Ngữ cảnh chạy.
    """
    repo = find_repo_root()
    local = load_local_paths(repo)
    return RunContext(
        repo=repo,
        local=local,
        binaries=LlamaBinaries(local.llama_bin_dir),
        runtime=load_runtime(repo.configs / "runtime.toml"),
        models=load_models(repo.configs / "models.toml"),
    )


def assemble_manifest(
    ctx: RunContext,
    profile: RuntimeProfile,
    model_id: str,
    *,
    verify_model: bool,
) -> tuple[dict[str, object], ModelCheck | None]:
    """Thăm dò môi trường và dựng manifest cho một model và chế độ chạy.

    Args:
        ctx: Ngữ cảnh chạy.
        profile: Chế độ chạy (có thể đã override số slot).
        model_id: Id model.
        verify_model: Có băm lại file model để kiểm tra sha256 hay không.

    Returns:
        Manifest và kết quả kiểm tra model (``None`` nếu không kiểm tra).
    """
    model = ctx.model(model_id)
    check = require_verified(model, ctx.local.models_dir) if verify_model else None
    inputs = ManifestInputs(
        engine_pin=ctx.runtime.engine,
        engine_version=probe_engine(ctx.binaries),
        device=probe_device(ctx.binaries, ctx.runtime.engine.device),
        profile=profile,
        sampling=ctx.runtime.sampling,
        model=model,
        model_check=check,
        config_hashes=hash_config_files(ctx.repo.configs),
        host=probe_host(),
        git=probe_git(ctx.repo.root),
    )
    return build_manifest(inputs), check

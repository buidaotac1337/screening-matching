"""Dựng mọi thứ cho một lần chạy trích xuất: server, prompt, normalizer, manifest, key."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.ingestion.keys import ExtractIdentity
from screening_matching.ingestion.pipeline import RunSpec
from screening_matching.ingestion.prompt import load_schema, render_system_prompt
from screening_matching.llm.embeddings import EmbeddingClient, EmbeddingLaunch
from screening_matching.llm.server import LlamaServer, ServerLaunch
from screening_matching.repro.hashing import sha256_json, sha256_text
from screening_matching.repro.manifest import manifest_hash
from screening_matching.repro.model_check import require_verified
from screening_matching.repro.run_context import RunContext, assemble_manifest
from screening_matching.skills.config import build_normalizer, load_normalization_config
from screening_matching.skills.normalizer import Embedder
from screening_matching.telemetry import TELEMETRY_FILE, JsonlTelemetry
from screening_matching.typed_mapping import get_int, get_str, get_table


@dataclass(frozen=True, slots=True)
class Arm:
    """Một cấu hình chạy (một arm của ablation §5.2 hoặc một model của bake-off).

    Attributes:
        model_id: Model trong ``models.toml``.
        mode: Chế độ chạy trong ``runtime.toml`` (``audit``/``throughput``).
        parallel: Số slot.
        prompt: Tên prompt trong ``extraction.toml`` (``verbose``/``compact``).
        grammar: Ép JSON schema.
        cache_prompt: Bật prefix cache.
    """

    model_id: str
    mode: str
    parallel: int
    prompt: str
    grammar: bool
    cache_prompt: bool

    @property
    def label(self) -> str:
        """Tên ngắn dùng cho log và run_id."""
        flags = f"{'g' if self.grammar else 'nog'}-{'c' if self.cache_prompt else 'noc'}"
        return f"{self.model_id}-{self.mode}-np{self.parallel}-{self.prompt}-{flags}"


@dataclass(frozen=True, slots=True)
class ExtractionConfig:
    """Nội dung ``configs/extraction.toml``.

    Attributes:
        model: Model mặc định.
        schema_path: Schema IR.
        prompt: Prompt mặc định.
        prompts: Tên prompt → file.
        ctx_per_slot: Context mỗi slot.
        commit_every: Số tài liệu mỗi transaction.
    """

    model: str
    schema_path: Path
    prompt: str
    prompts: dict[str, Path]
    ctx_per_slot: int
    commit_every: int


def load_extraction_config(ctx: RunContext) -> ExtractionConfig:
    """Đọc ``configs/extraction.toml``.

    Args:
        ctx: Ngữ cảnh chạy.

    Returns:
        Cấu hình.
    """
    root = read_toml(ctx.repo.configs / "extraction.toml")
    prompts = get_table(root, "prompts")
    return ExtractionConfig(
        model=get_str(root, "model"),
        schema_path=ctx.repo.root / get_str(root, "schema"),
        prompt=get_str(root, "prompt"),
        prompts={name: ctx.repo.root / get_str(prompts, name) for name in prompts},
        ctx_per_slot=get_int(root, "ctx_per_slot"),
        commit_every=get_int(root, "commit_every"),
    )


@contextmanager
def embedding_service(ctx: RunContext, log_dir: Path) -> Iterator[EmbeddingClient]:
    """Chạy server embedding trên CPU cho bước chuẩn hóa §4D.

    Args:
        ctx: Ngữ cảnh chạy.
        log_dir: Thư mục log.

    Yields:
        Client embedding.
    """
    config = load_normalization_config(ctx.repo.configs)
    launch = EmbeddingLaunch(
        model_path=require_verified(ctx.model(config.embedding_model), ctx.local.models_dir).path,
        ctx_size=config.ctx_size,
        threads=config.threads,
        log_path=log_dir / "embedding.log",
    )
    with LlamaServer(ctx.binaries, launch) as server:
        yield EmbeddingClient(server.base_url)


@contextmanager
def llm_service(ctx: RunContext, arm: Arm, log_dir: Path) -> Iterator[str]:
    """Chạy ``llama-server`` cho một arm.

    Args:
        ctx: Ngữ cảnh chạy.
        arm: Cấu hình chạy.
        log_dir: Thư mục log.

    Yields:
        Địa chỉ gốc của server.
    """
    config = load_extraction_config(ctx)
    profile = ctx.runtime.profile(arm.mode).with_overrides(
        n_parallel=arm.parallel, ctx_per_slot=config.ctx_per_slot, cache_prompt=arm.cache_prompt
    )
    launch = ServerLaunch(
        model_path=require_verified(ctx.model(arm.model_id), ctx.local.models_dir).path,
        device=ctx.runtime.engine.device,
        profile=profile,
        seed=ctx.runtime.sampling.seed,
        log_path=log_dir / f"{arm.label}.log",
    )
    with LlamaServer(ctx.binaries, launch) as server:
        yield server.base_url


@dataclass(frozen=True, slots=True)
class PreparedRun:
    """Mọi thứ đã sẵn sàng để chạy một arm.

    Attributes:
        spec: Cấu hình ghi kết quả.
        system: System prompt đã render.
        manifest: Manifest của lần chạy.
    """

    spec: RunSpec
    system: str
    manifest: dict[str, object]


def prepare_run(ctx: RunContext, arm: Arm, embedder: Embedder | None) -> PreparedRun:
    """Render prompt, dựng manifest, ``extract_key`` và ``run_id`` cho một arm.

    Args:
        ctx: Ngữ cảnh chạy.
        arm: Cấu hình chạy.
        embedder: Client embedding cho bước chuẩn hóa.

    Returns:
        Lần chạy đã chuẩn bị.
    """
    config = load_extraction_config(ctx)
    schema = load_schema(config.schema_path)
    system = render_system_prompt(config.prompts[arm.prompt].read_text(encoding="utf-8"), schema)
    profile = ctx.runtime.profile(arm.mode).with_overrides(
        n_parallel=arm.parallel, ctx_per_slot=config.ctx_per_slot, cache_prompt=arm.cache_prompt
    )
    manifest, _ = assemble_manifest(ctx, profile, arm.model_id, verify_model=False)
    manifest["extraction"] = {"prompt": arm.prompt, "grammar": arm.grammar}
    model = ctx.model(arm.model_id)
    identity = ExtractIdentity(
        model_sha256=model.sha256,
        quant=model.quant,
        prompt_sha256=sha256_text(system),
        schema_sha256=sha256_json(schema) if arm.grammar else "none",
        sampling=ctx.runtime.sampling,
        engine_commit=ctx.runtime.engine.commit,
        mode=arm.mode,
    )
    embed_model = ctx.model(load_normalization_config(ctx.repo.configs).embedding_model)
    normalizer, digest = build_normalizer(ctx.repo.configs, embedder, embed_model.sha256)
    stamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S%fZ")
    spec = RunSpec(
        run_id=f"{stamp}-{arm.label}",
        manifest_hash=manifest_hash(manifest),
        identity=identity,
        schema=schema,
        normalizer=normalizer,
        normalizer_digest=digest,
        commit_every=config.commit_every,
        model_id=arm.model_id,
        concurrency=arm.parallel,
        telemetry=JsonlTelemetry(ctx.repo.root / TELEMETRY_FILE),
    )
    return PreparedRun(spec=spec, system=system, manifest=manifest)

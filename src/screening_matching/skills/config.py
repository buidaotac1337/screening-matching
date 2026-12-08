"""Dựng bộ chuẩn hóa kỹ năng từ ``configs/normalization.toml`` và ``configs/skills/``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.repro.hashing import combine_keys, sha256_file
from screening_matching.skills.normalizer import Embedder, SkillNormalizer
from screening_matching.skills.taxonomy import load_taxonomy
from screening_matching.typed_mapping import get_float, get_int, get_list, get_str


@dataclass(frozen=True, slots=True)
class NormalizationConfig:
    """Nội dung ``normalization.toml``.

    Attributes:
        embedding_model: Id model embedding trong ``models.toml``.
        threshold: Cosine tối thiểu của bước embedding.
        ctx_size: Context của server embedding.
        threads: Số luồng CPU của server embedding.
        strip_prefixes: Tiền tố chung bỏ khi làm sạch.
    """

    embedding_model: str
    threshold: float
    ctx_size: int
    threads: int
    strip_prefixes: tuple[str, ...]


def load_normalization_config(configs: Path) -> NormalizationConfig:
    """Đọc ``normalization.toml``.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Cấu hình.
    """
    table = read_toml(configs / "normalization.toml")
    return NormalizationConfig(
        embedding_model=get_str(table, "embedding_model"),
        threshold=get_float(table, "threshold"),
        ctx_size=get_int(table, "ctx_size"),
        threads=get_int(table, "threads"),
        strip_prefixes=tuple(str(item) for item in get_list(table, "strip_prefixes")),
    )


def build_normalizer(
    configs: Path, embedder: Embedder | None, embedding_sha256: str = "none"
) -> tuple[SkillNormalizer, str]:
    """Bộ chuẩn hóa và hash cấu hình của nó (thành phần của ``norm_key``, SPEC §4F).

    Args:
        configs: Thư mục ``configs/``.
        embedder: Client embedding, hoặc ``None`` để bỏ bước embedding.
        embedding_sha256: sha256 model embedding (``"none"`` khi không dùng).

    Returns:
        (bộ chuẩn hóa, ``normalizer_digest``).
    """
    config = load_normalization_config(configs)
    skills_dir = configs / "skills"
    digest = combine_keys(
        sha256_file(skills_dir / "skills_alias.csv"),
        sha256_file(skills_dir / "skills_master.csv"),
        embedding_sha256 if embedder is not None else "none",
        repr(config.threshold),
        repr(config.strip_prefixes),
    )
    normalizer = SkillNormalizer(
        load_taxonomy(skills_dir), config.strip_prefixes, config.threshold, embedder
    )
    return normalizer, digest

"""Dựng ngữ cảnh sinh dữ liệu cỡ nhỏ cho test."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

from screening_matching.config.paths import find_repo_root
from screening_matching.gen.bank import Catalog, load_catalog
from screening_matching.gen.build import GenContext, docs_created_at
from screening_matching.gen.data_hash import dataset_digest
from screening_matching.gen.pipeline import GenerationPlan, GenerationSummary, generate_dataset
from screening_matching.gen.render_pdf import PdfStyle
from screening_matching.gen.settings import GeneratorSettings, load_settings
from screening_matching.skills.taxonomy import load_taxonomy
from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import migrate

WINDOWS_FONTS = Path("C:/Windows/Fonts")


def small_settings(open_jds: int = 4, closed_jds: int = 2) -> GeneratorSettings:
    """Tham số thật nhưng ít JD để test chạy nhanh."""
    repo = find_repo_root()
    settings = load_settings(repo.configs / "generator.toml")
    scale = replace(settings.scale, open_jds=open_jds, closed_jds=closed_jds)
    return replace(settings, scale=scale)


def real_catalog() -> Catalog:
    """Catalog đọc từ ``configs/``."""
    repo = find_repo_root()
    return load_catalog(repo.configs, load_taxonomy(repo.configs / "skills"))


def make_context(docs_dir: Path, settings: GeneratorSettings | None = None) -> GenContext:
    """Ngữ cảnh sinh ghi tài liệu vào ``docs_dir``."""
    used = settings or small_settings()
    docs_dir.mkdir(parents=True, exist_ok=True)
    return GenContext(
        settings=used,
        catalog=real_catalog(),
        docs_dir=docs_dir,
        pdf_style=PdfStyle(
            regular=WINDOWS_FONTS / used.docs.font_regular,
            bold=WINDOWS_FONTS / used.docs.font_bold,
            created=docs_created_at(used),
        ),
        generator_sha256="test",
    )


def fonts_available() -> bool:
    """Máy có font Arial để render PDF không."""
    return (WINDOWS_FONTS / "arial.ttf").is_file() and (WINDOWS_FONTS / "arialbd.ttf").is_file()


def run_generation(
    root: Path, plan: GenerationPlan, settings: GeneratorSettings | None = None
) -> tuple[sqlite3.Connection, GenerationSummary, dict[str, str]]:
    """Sinh một bộ dữ liệu vào ``root`` và trả kết nối (người gọi phải đóng)."""
    db = root / "mock.sqlite"
    migrate(db)
    ctx = make_context(root / "docs", settings)
    conn = connect(db)
    summary = generate_dataset(ctx, plan, conn)
    return conn, summary, dataset_digest(conn, ctx.docs_dir)

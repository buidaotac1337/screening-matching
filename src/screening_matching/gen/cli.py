"""Sinh bộ dữ liệu tổng hợp: ``uv run poe gen-data [--s-cvs N] [--t-cvs N] [--force]``.

Ghi vào cơ sở dữ liệu (mặc định ``data/mock_db.sqlite``), PDF/DOCX vào thư mục ``docs/`` cạnh
file DB, và một manifest ``<tên DB>.dataset.json`` chứa hash nội dung để kiểm tra tái lập.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from screening_matching.config.paths import RepoPaths, find_repo_root, load_fonts_dir
from screening_matching.console import setup_cli_logging
from screening_matching.gen.bank import load_catalog
from screening_matching.gen.build import DOCS_DIRNAME, GenContext, docs_created_at
from screening_matching.gen.data_hash import dataset_digest
from screening_matching.gen.pipeline import GenerationPlan, generate_dataset
from screening_matching.gen.render_pdf import PdfStyle
from screening_matching.gen.settings import GeneratorSettings, load_settings
from screening_matching.repro.hashing import sha256_file, sha256_json
from screening_matching.skills.taxonomy import load_taxonomy
from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import migrate

LOGGER = logging.getLogger(__name__)
DEFAULT_CHUNK: Final = 2000
# Config và code quyết định dữ liệu sinh ra; đổi bất kỳ file nào thì dấu vân tay đổi.
FINGERPRINT_GLOBS: Final = (
    "configs/generator.toml",
    "configs/generator/*",
    "configs/skills/skills_master.csv",
    "configs/skills/skills_alias.csv",
    "src/screening_matching/gen/*.py",
    "src/screening_matching/text/*.py",
)


def parse_args(argv: list[str], settings: GeneratorSettings, repo: RepoPaths) -> argparse.Namespace:
    """Đọc tham số dòng lệnh.

    Args:
        argv: Tham số (không gồm tên chương trình).
        settings: Tham số bộ sinh (để lấy mặc định).
        repo: Đường dẫn repo.

    Returns:
        Namespace gồm ``s_cvs``, ``t_cvs``, ``db``, ``workers``, ``force``.
    """
    parser = argparse.ArgumentParser(description="Sinh dữ liệu tổng hợp (SPEC §4A).")
    parser.add_argument("--s-cvs", type=int, default=settings.scale.s_layer_cvs)
    parser.add_argument("--t-cvs", type=int, default=settings.scale.t_layer_cvs)
    parser.add_argument("--db", type=Path, default=repo.data / "mock_db.sqlite")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    parser.add_argument("--force", action="store_true", help="xóa DB và thư mục docs cũ")
    return parser.parse_args(argv)


def generator_fingerprint(repo: RepoPaths) -> str:
    """Dấu vân tay của bộ sinh: hash của mọi file config và code quyết định dữ liệu.

    Args:
        repo: Đường dẫn repo.

    Returns:
        sha256 hex.
    """
    files = sorted({path for pattern in FINGERPRINT_GLOBS for path in repo.root.glob(pattern)})
    return sha256_json(
        {path.relative_to(repo.root).as_posix(): sha256_file(path) for path in files}
    )


def prepare_output(db: Path, *, force: bool) -> Path:
    """Chuẩn bị file DB và thư mục docs trống.

    Args:
        db: File cơ sở dữ liệu.
        force: Xóa dữ liệu cũ nếu có.

    Returns:
        Thư mục docs.

    Raises:
        FileExistsError: Nếu dữ liệu cũ tồn tại mà không có ``force``.
    """
    docs_dir = db.parent / DOCS_DIRNAME
    leftovers = [path for path in (db, docs_dir) if path.exists()]
    if leftovers and not force:
        msg = f"đã có dữ liệu ({leftovers}); chạy lại với --force để sinh mới"
        raise FileExistsError(msg)
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db}{suffix}").unlink(missing_ok=True)
    shutil.rmtree(docs_dir, ignore_errors=True)
    docs_dir.mkdir(parents=True)
    return docs_dir


def main(argv: list[str] | None = None) -> int:
    """Điểm vào dòng lệnh.

    Args:
        argv: Tham số; mặc định lấy từ ``sys.argv``.

    Returns:
        Mã thoát ``0``.
    """
    setup_cli_logging()
    # fontTools ghi log INFO cho từng bảng font khi subset; không có ích ở đây.
    logging.getLogger("fontTools").setLevel(logging.WARNING)
    repo = find_repo_root()
    settings = load_settings(repo.configs / "generator.toml")
    args = parse_args(sys.argv[1:] if argv is None else argv, settings, repo)
    db: Path = args.db
    docs_dir = prepare_output(db, force=args.force)
    fonts = load_fonts_dir(repo)
    ctx = GenContext(
        settings=settings,
        catalog=load_catalog(repo.configs, load_taxonomy(repo.configs / "skills")),
        docs_dir=docs_dir,
        pdf_style=PdfStyle(
            regular=fonts / settings.docs.font_regular,
            bold=fonts / settings.docs.font_bold,
            created=docs_created_at(settings),
        ),
        generator_sha256=generator_fingerprint(repo),
    )
    migrate(db)
    plan = GenerationPlan(args.s_cvs, args.t_cvs, args.workers, DEFAULT_CHUNK)
    conn = connect(db)
    try:
        summary = generate_dataset(ctx, plan, conn)
        digest = dataset_digest(conn, docs_dir)
    finally:
        conn.close()
    manifest = {
        "seed": settings.seed,
        "as_of": settings.as_of.isoformat(),
        "s_cvs": plan.s_cvs,
        "t_cvs": plan.t_cvs,
        "counts": {"jds": summary.jds, "cvs": summary.cvs, "relevance": summary.relevance_rows},
        "generator_sha256": ctx.generator_sha256,
        "fonts_sha256": {
            p.name: sha256_file(p) for p in (ctx.pdf_style.regular, ctx.pdf_style.bold)
        },
        "llm_writer": None,
        "digest": digest,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    target = db.with_suffix(".dataset.json")
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    LOGGER.info("hash dữ liệu: %s (ghi ở %s)", digest["total"], target)
    return 0


if __name__ == "__main__":
    sys.exit(main())

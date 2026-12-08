"""Trích xuất IR cho CV chưa có IR hiện hành (backfill lớp T): ``uv run poe extract``.

Mặc định dùng model, prompt trong ``configs/extraction.toml`` và chế độ ``throughput`` trong
``runtime.toml``. CV đã có ``ir_scoring`` được bỏ qua, trừ khi truyền ``--all``.
"""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from screening_matching.console import setup_cli_logging
from screening_matching.ingestion.extractor import ExtractSettings, LlamaExtractor
from screening_matching.ingestion.pipeline import extract_all, load_documents
from screening_matching.ingestion.session import (
    Arm,
    embedding_service,
    llm_service,
    load_extraction_config,
    prepare_run,
)
from screening_matching.repro.run_context import load_run_context
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--prefix", default="cv-t-", help="Tiền tố mã CV cần trích xuất")
    parser.add_argument("--limit", type=int, default=0, help="Tối đa bao nhiêu CV (0 = tất cả)")
    parser.add_argument("--mode", default="throughput", choices=("audit", "throughput"))
    parser.add_argument("--all", action="store_true", help="Trích xuất lại cả CV đã có IR")
    args = parser.parse_args()
    ctx = load_run_context()
    config = load_extraction_config(ctx)
    db = ctx.repo.root / args.db
    conn = connect(db)
    rows = conn.execute(
        "SELECT doc_id FROM documents WHERE kind = 'cv' AND doc_id LIKE ? || '%'"
        " AND (? OR doc_id NOT IN (SELECT doc_id FROM ir_scoring)) ORDER BY doc_id",
        (args.prefix, int(args.all)),
    )
    ids = [row[0] for row in rows]
    ids = ids[: args.limit] if args.limit else ids
    profile = ctx.runtime.profile(args.mode)
    arm = Arm(
        config.model,
        args.mode,
        profile.n_parallel,
        config.prompt,
        grammar=True,
        cache_prompt=profile.cache_prompt,
    )
    log_dir = ctx.repo.results / "logs"
    LOGGER.info("trích xuất %d CV bằng %s", len(ids), arm.label)
    try:
        with embedding_service(ctx, log_dir) as embedder, llm_service(ctx, arm, log_dir) as url:
            prepared = prepare_run(ctx, arm, embedder)
            settings = ExtractSettings(
                system=prepared.system,
                schema=prepared.spec.schema,
                sampling=ctx.runtime.sampling,
                cache_prompt=arm.cache_prompt,
                workers=arm.parallel,
            )
            started = time.perf_counter()
            docs = load_documents(conn, db.parent, ids)
            outcomes = extract_all(conn, LlamaExtractor(url, settings), prepared.spec, docs)
            elapsed = time.perf_counter() - started
    finally:
        conn.close()
    valid = sum(item.valid for item in outcomes)
    LOGGER.info(
        "xong %d CV (%d hợp lệ) trong %.0f s, %.1f CV/phút",
        len(outcomes),
        valid,
        elapsed,
        len(outcomes) / max(elapsed, 1e-9) * 60,
    )


if __name__ == "__main__":
    main()

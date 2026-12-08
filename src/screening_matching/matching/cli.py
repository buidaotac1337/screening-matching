"""Dòng lệnh matching: ``uv run poe match index`` rồi ``uv run poe match funnel``.

``index`` parse các CV chưa có text (rẻ, không cần SLM) rồi dựng lại chỉ mục FTS5 theo thứ tự
thời điểm nộp. ``funnel`` chạy phễu 1–N cho mọi JD đang mở và ghi ``match_topk``.
"""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.ingestion.pipeline import load_documents, parse_all
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import run_funnel
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("index", "funnel"))
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--include-archive", action="store_true", help="Bỏ cửa sổ T0")
    args = parser.parse_args()
    repo = find_repo_root()
    db = repo.root / args.db
    env = load_env(repo)
    conn = connect(db)
    started = time.perf_counter()
    try:
        if args.command == "index":
            missing = [
                row[0]
                for row in conn.execute(
                    "SELECT doc_id FROM documents WHERE kind = 'cv'"
                    " AND doc_id NOT IN (SELECT doc_id FROM doc_text) ORDER BY doc_id"
                )
            ]
            parse_all(conn, load_documents(conn, db.parent, missing))
            count = env.indexer().rebuild(conn)
            LOGGER.info("parse %d CV, index %d CV", len(missing), count)
        else:
            reports = run_funnel(
                conn, env, load_open_jds(conn), include_archive=args.include_archive
            )
            pending = sum(len(report.pending) for report in reports)
            LOGGER.info("phễu %d JD, %d CV chờ trích xuất lazy", len(reports), pending)
    finally:
        conn.close()
    LOGGER.info("xong trong %.1f s", time.perf_counter() - started)


if __name__ == "__main__":
    main()

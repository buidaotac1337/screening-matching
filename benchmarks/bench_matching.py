"""Benchmark chất lượng matching (SPEC §5.3): heuristic, BM25, ablation, recall T1, lớp T.

``--suite s``: lớp S (IR oracle) trong cửa sổ T0 và cả kho. ``--suite t``: lớp T, IR trích xuất
so với IR oracle trên cùng tập CV (cần chạy ``poe extract`` trước). Kết quả ghi
``benchmarks/results/matching/quality_<suite>.json``.
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import time
from dataclasses import asdict
from pathlib import Path

from benchmarks.capacity.results_io import write_json
from benchmarks.matching.metrics import summarize
from benchmarks.matching.quality import (
    Universe,
    ablation_report,
    bm25_rankings,
    heuristic_rankings,
    load_labels,
    oracle_rows,
    t1_recall,
)
from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import read_toml
from screening_matching.console import setup_cli_logging
from screening_matching.matching.env import MatchEnv, load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import load_ir_rows, window_since
from screening_matching.repro.environment import probe_host
from screening_matching.storage.connection import connect
from screening_matching.typed_mapping import get_list, get_table

LOGGER = logging.getLogger(__name__)
S_PREFIXES = ("cv-s-", "cv-h-")


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("s", "t"), default="s")
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    args = parser.parse_args()
    repo = find_repo_root()
    env = load_env(repo)
    eval_toml = read_toml(repo.configs / "eval.toml")
    ks = [int(str(k)) for k in get_list(get_table(eval_toml, "matching"), "t1_recall_k")]
    conn = connect(repo.root / args.db, read_only=True)
    try:
        body = s_suite(conn, env, ks) if args.suite == "s" else t_suite(conn, env, repo.configs)
    finally:
        conn.close()
    write_json(
        repo.results / "matching" / f"quality_{args.suite}.json",
        {"host": asdict(probe_host()), "weights": env.config.weights.version, **body},
    )


def s_suite(conn: sqlite3.Connection, env: MatchEnv, ks: list[int]) -> dict[str, object]:
    """Lớp S: cửa sổ T0 (mặc định) và cả kho.

    Args:
        conn: Kết nối chỉ đọc.
        env: Tài nguyên matching.
        ks: Các mức K của recall T1.

    Returns:
        Kết quả theo phạm vi.
    """
    requirements = load_open_jds(conn)
    out: dict[str, object] = {"jds": len(requirements)}
    for scope, since in (("window", window_since(env.config)), ("archive", None)):
        rows = [row for row in load_ir_rows(conn, since) if row[0].startswith(S_PREFIXES)]
        universe = Universe(rows, load_labels(conn, {row[0] for row in rows}))
        started = time.perf_counter()
        bm25 = bm25_rankings(conn, env, requirements, since, max(ks))
        t1_ms = (time.perf_counter() - started) * 1000 / max(len(requirements), 1)
        started = time.perf_counter()
        ablation = ablation_report(env, universe, requirements)
        LOGGER.info("%s: %d CV, ablation %.1f s", scope, len(rows), time.perf_counter() - started)
        out[scope] = {
            "cvs": len(rows),
            "heuristic": ablation["full"],
            "bm25": summarize(bm25, universe.labels),
            "ablation": ablation,
            "t1": {**t1_recall(bm25, universe.labels, ks), "ms_per_jd": round(t1_ms, 1)},
        }
    return out


def t_suite(conn: sqlite3.Connection, env: MatchEnv, configs: Path) -> dict[str, object]:
    """Lớp T: cùng tập CV, IR trích xuất so với IR oracle; chênh lệch = phần mất do trích xuất.

    Args:
        conn: Kết nối chỉ đọc.
        env: Tài nguyên matching.
        configs: Thư mục ``configs/``.

    Returns:
        Metric của hai loại IR.
    """
    requirements = load_open_jds(conn)
    extracted = [row for row in load_ir_rows(conn, None) if row[0].startswith("cv-t-")]
    members = {row[0] for row in extracted}
    labels = load_labels(conn, members)
    oracle = oracle_rows(conn, configs, sorted(members))
    return {
        "cvs": len(extracted),
        "extracted": summarize(heuristic_rankings(env, extracted, requirements), labels),
        "oracle": summarize(heuristic_rankings(env, oracle, requirements), labels),
    }


if __name__ == "__main__":
    main()

"""Benchmark cache (SPEC §5.7): chi phí invalidation, độ cũ và tỷ lệ truy vấn trúng dòng dirty.

Chạy trên bản sao DB (``data/bench_cache.sqlite``) vì các kịch bản ghi lại ``match_topk``.
Phần CPU (chấm lại, chuẩn hóa lại) đo trực tiếp; phần GPU (trích xuất lại) tính từ R đo ở M2
(``extraction/bakeoff.json``), ghi rõ là ước tính. Kết quả: ``benchmarks/results/cache.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sqlite3
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from benchmarks.capacity.results_io import write_json
from benchmarks.report.md import Results
from benchmarks.report.sections_perf import best_rate, request_latency_s
from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import read_toml
from screening_matching.console import setup_cli_logging
from screening_matching.matching.env import MatchEnv, load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import load_ir_rows, run_funnel, window_since
from screening_matching.matching.n1 import match_cv
from screening_matching.repro.environment import probe_host
from screening_matching.skills.config import build_normalizer
from screening_matching.storage.connection import connect, copy_database
from screening_matching.typed_mapping import get_str

LOGGER = logging.getLogger(__name__)
DAILY_CVS = 200
QUERIES = 10_000
DISPLAY_K = 50


def timed(action: Callable[[], object]) -> float:
    """Thời gian chạy một hàm không tham số (ms).

    Args:
        action: Hàm.

    Returns:
        Mili giây.
    """
    started = time.perf_counter()
    action()
    return (time.perf_counter() - started) * 1000.0


def invalidation_costs(
    conn: sqlite3.Connection, env: MatchEnv, rate: float, latency_s: float | None
) -> dict[str, object]:
    """Chi phí từng kịch bản invalidation.

    Args:
        conn: Kết nối ghi (bản sao).
        env: Tài nguyên matching.
        rate: R (CV/phút) để ước tính phần trích xuất hàng loạt.
        latency_s: Độ trễ một request trích xuất (cho độ cũ khi đổi 1 CV).

    Returns:
        Kịch bản → số đo.
    """
    requirements = load_open_jds(conn)
    one_jd = sorted(requirements)[0]
    window_ids = [row[0] for row in load_ir_rows(conn, window_since(env.config))]
    cv = window_ids[len(window_ids) // 2]
    extract_s = latency_s if latency_s is not None else 60.0 / rate
    cv_match_ms = timed(lambda: match_cv(conn, env, cv, write=True))
    jd_ms = timed(lambda: run_funnel(conn, env, {one_jd: requirements[one_jd]}))
    all_ms = timed(lambda: run_funnel(conn, env, requirements))
    raws = _distinct_raw_skills(conn, window_ids)
    normalizer, _ = build_normalizer(find_repo_root().configs, None)
    alias_ms = timed(lambda: normalizer.normalize_many(raws))
    lazy_cap = env.config.funnel.lazy_cap_per_jd
    return {
        "rate_cv_per_min": round(rate, 2),
        "window_cvs": len(window_ids),
        "change_one_cv": {
            "recompute": "extract + norm + N–1 (chèn vào top-K mọi JD)",
            "extract_s_one_request": round(extract_s, 2),
            "match_ms": round(cv_match_ms, 1),
            "stale_window_s": round(extract_s + cv_match_ms / 1000, 2),
        },
        "change_one_jd": {
            "recompute": "phễu T0–T2 cho JD đó + lazy cho CV chưa trích xuất",
            "funnel_ms": round(jd_ms, 1),
            "stale_window_s_no_lazy": round(jd_ms / 1000, 2),
            "stale_window_s_full_lazy_estimate": round(jd_ms / 1000 + lazy_cap * 60 / rate, 1),
        },
        "change_weights": {
            "recompute": f"chỉ T2 + ghi top-K cho {len(requirements)} JD; không trích xuất lại",
            "rescore_all_ms": round(all_ms, 1),
        },
        "change_alias": {
            "recompute": "chuẩn hóa lại từ skills_raw (không gọi LLM) + T2",
            "distinct_raw_skills": len(raws),
            "renormalize_ms": round(alias_ms, 1),
            "rescore_all_ms": round(all_ms, 1),
        },
        "change_model": {
            "recompute": "trích xuất lại toàn bộ cửa sổ (ước tính theo R)",
            "estimate_h": round(len(window_ids) / rate / 60, 1),
        },
    }


def _distinct_raw_skills(conn: sqlite3.Connection, doc_ids: list[str]) -> list[str]:
    """Chuỗi kỹ năng thô khác nhau trong scoring IR của các CV."""
    raws: set[str] = set()
    for (ir_json,) in conn.execute(
        "SELECT ir_json FROM ir_scoring WHERE doc_id IN (SELECT value FROM json_each(?))",
        (json.dumps(doc_ids),),
    ):
        for item in json.loads(ir_json).get("skills_raw", []):
            raws.add(str(item.get("raw", "")))
    return sorted(raws)


def dirty_hits(conn: sqlite3.Connection, seed: int) -> dict[str, object]:
    """Tỷ lệ truy vấn 1–N trả về dòng của CV đang dirty khi một ngày CV cập nhật chưa chấm lại.

    Lấy ngẫu nhiên ``DAILY_CVS`` CV đang có trong ``match_topk`` làm "vừa đổi"; mỗi truy vấn là
    top ``DISPLAY_K`` của một JD ngẫu nhiên. Không ghi gì vào DB.

    Args:
        conn: Kết nối.
        seed: Seed.

    Returns:
        Tỷ lệ truy vấn có ít nhất một dòng dirty và tỷ lệ dòng dirty.
    """
    rng = random.Random(seed)  # noqa: S311 — mẫu có seed
    cvs = [r[0] for r in conn.execute("SELECT DISTINCT cv_id FROM match_topk ORDER BY cv_id")]
    jds = [r[0] for r in conn.execute("SELECT DISTINCT jd_id FROM match_topk ORDER BY jd_id")]
    dirty = set(rng.sample(cvs, min(DAILY_CVS, len(cvs))))
    tops = {
        jd: [r[0] for r in conn.execute(
            "SELECT cv_id FROM match_topk WHERE jd_id = ? ORDER BY score DESC, cv_id LIMIT ?",
            (jd, DISPLAY_K))]
        for jd in jds
    }  # fmt: skip
    hit_queries = rows = dirty_rows = 0
    for _ in range(QUERIES):
        top = tops[rng.choice(jds)]
        found = sum(1 for cv in top if cv in dirty)
        hit_queries += int(found > 0)
        rows += len(top)
        dirty_rows += found
    return {
        "dirty_cvs": len(dirty),
        "cvs_in_topk": len(cvs),
        "queries": QUERIES,
        "k": DISPLAY_K,
        "queries_with_dirty_row": round(hit_queries / QUERIES, 4),
        "dirty_row_rate": round(dirty_rows / max(rows, 1), 4),
    }


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--work-db", type=Path, default=Path("data/bench_cache.sqlite"))
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()
    repo = find_repo_root()
    env = load_env(repo)
    model = get_str(read_toml(repo.configs / "extraction.toml"), "model")
    found = best_rate(Results(repo.results), model)
    rate = found[0] if found else 1.0
    work = repo.root / args.work_db
    copy_database(repo.root / args.db, work)
    conn = connect(work)
    try:
        body = {
            "host": asdict(probe_host()),
            "rate_source": None if found is None else found[1],
            "invalidation": invalidation_costs(
                conn, env, rate, request_latency_s(Results(repo.results), model)
            ),
            "dirty": dirty_hits(conn, args.seed),
        }
    finally:
        conn.close()
    write_json(repo.results / "cache.json", body)
    LOGGER.info("ghi %s", repo.results / "cache.json")


if __name__ == "__main__":
    main()

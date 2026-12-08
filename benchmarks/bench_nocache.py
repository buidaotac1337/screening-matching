"""Baseline "không cache" cho §5.4: chấm T2 trực tiếp trên top T1 cho từng truy vấn 1–N.

Mỗi truy vấn làm đúng phần việc mà ``match_topk`` tính sẵn: tìm T1 bằng FTS5, đọc IR của các CV
trúng, dựng ma trận và chấm heuristic, lấy top-K. Không ghi gì vào DB. Chạy tuần tự từng JD (một
lõi) để ra latency phục vụ của một request, đặt cạnh p50/p95/p99 khi đọc từ cache.
Kết quả: ``benchmarks/results/nocache/<label>.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from benchmarks.capacity.results_io import write_json
from benchmarks.capacity.stats import percentile
from benchmarks.load_search import PERCENTILES, pin_cpus
from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.matching.env import MatchEnv, load_env
from screening_matching.matching.features import build_cv_matrix, build_jd_matrix, load_open_jds
from screening_matching.matching.fts import build_query, t1_search, window_start_rowid
from screening_matching.matching.funnel import jd_skills, load_ir_rows, window_since
from screening_matching.matching.scoring import score_matrix, top_k
from screening_matching.typed_mapping import Mapping

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class QueryTiming:
    """Thời gian một truy vấn không cache (ms).

    Attributes:
        t1_ms: Tìm FTS5 top T1.
        t2_ms: Đọc IR, dựng ma trận, chấm, lấy top-K.
        hits: Số CV T1 có IR được chấm.
    """

    t1_ms: float
    t2_ms: float
    hits: int

    @property
    def total_ms(self) -> float:
        """Tổng T1 + T2."""
        return self.t1_ms + self.t2_ms


def query_once(
    conn: sqlite3.Connection, env: MatchEnv, jd_id: str, req: Mapping, k: int
) -> QueryTiming:
    """Một truy vấn 1–N tính từ đầu, không đọc ``match_topk``.

    Args:
        conn: Kết nối chỉ đọc.
        env: Cấu hình và tài nguyên matching.
        jd_id: Mã JD.
        req: Yêu cầu của JD.
        k: Số ứng viên trả về.

    Returns:
        Thời gian từng phần.
    """
    funnel = env.config.funnel
    since = window_since(env.config)
    started = time.perf_counter()
    query = build_query(jd_skills(req), env.taxonomy, env.symbols)
    hits = t1_search(conn, query, window_start_rowid(conn, since), funnel.t1_top_k)
    mid = time.perf_counter()
    vocab = env.vocabulary()
    jds = build_jd_matrix({jd_id: req}, vocab)
    rows = load_ir_rows(conn, since, hits)
    cvs = build_cv_matrix(rows, vocab)
    top_k(score_matrix(cvs, jds, env.config.weights).score, k)
    done = time.perf_counter()
    return QueryTiming((mid - started) * 1000.0, (done - mid) * 1000.0, len(rows))


def summarize(timings: list[QueryTiming]) -> dict[str, float]:
    """p50/p95/p99 của T1, T2 và tổng.

    Args:
        timings: Các lần đo.

    Returns:
        Phân vị (ms) và số mẫu.
    """
    out: dict[str, float] = {"n": float(len(timings))}
    for name, values in (
        ("t1", [t.t1_ms for t in timings]),
        ("t2", [t.t2_ms for t in timings]),
        ("total", [t.total_ms for t in timings]),
    ):
        for q in PERCENTILES:
            out[f"{name}_p{q}"] = round(percentile(values, q), 3)
    out["hits_mean"] = round(sum(t.hits for t in timings) / max(len(timings), 1), 1)
    return out


def parse_args() -> argparse.Namespace:
    """Tham số dòng lệnh.

    Returns:
        Tham số.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument(
        "--passes", type=int, default=3, help="Số vòng qua mọi JD (vòng 0 = warm-up)"
    )
    parser.add_argument("--cpus", default="", help="Ghim vào các lõi này, ví dụ 0-11")
    parser.add_argument("--label", default="default", help="Tên tệp kết quả")
    return parser.parse_args()


def main() -> None:
    """Đo mọi JD đang mở qua nhiều vòng, bỏ vòng đầu (warm-up page cache), ghi JSON."""
    setup_cli_logging()
    args = parse_args()
    cpus = pin_cpus(args.cpus)
    repo = find_repo_root()
    env = load_env(repo)
    db = repo.root / args.db
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        jds = load_open_jds(conn)
        timings: list[QueryTiming] = []
        for round_no in range(args.passes):
            batch = [query_once(conn, env, jd, req, args.k) for jd, req in sorted(jds.items())]
            if round_no > 0:
                timings.extend(batch)
    finally:
        conn.close()
    result = {"label": args.label, "db": args.db.as_posix(), "k": args.k, "cpus": cpus}
    result["jds"] = len(jds)
    result["t2_scope"] = "t1"  # §5.4: baseline chấm trên top T1, không phải cả cửa sổ
    result["summary"] = summarize(timings)
    write_json(repo.root / "benchmarks" / "results" / "nocache" / f"{args.label}.json", result)
    LOGGER.info("%s", json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()

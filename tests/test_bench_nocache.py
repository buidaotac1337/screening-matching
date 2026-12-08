"""Kiểm tra baseline không cache: kết quả khớp phễu và phân vị đúng."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from benchmarks.bench_nocache import QueryTiming, query_once, summarize
from screening_matching.config.paths import find_repo_root
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import run_funnel
from tests.gen_helpers import run_generation


def test_query_scores_t1_hits_like_funnel(tmp_path: Path) -> None:
    """Số CV được chấm bằng số CV T1 có IR mà phễu chấm cho cùng JD."""
    conn, _, _ = run_generation(tmp_path, GenerationPlan(120, 0, 1, 120))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    env = load_env(repo)
    env = replace(env, config=replace(env.config, funnel=replace(env.config.funnel, t2_scope="t1")))
    env.indexer().rebuild(conn)
    jds = load_open_jds(conn)
    reports = {r.jd_id: r for r in run_funnel(conn, env, jds)}
    for jd_id, req in jds.items():
        timing = query_once(conn, env, jd_id, req, 10)
        assert timing.hits == reports[jd_id].scored
        assert timing.total_ms >= timing.t1_ms >= 0.0
    conn.close()


def test_summary_percentiles() -> None:
    """Phân vị tổng lấy từ T1 + T2 của từng truy vấn."""
    timings = [QueryTiming(1.0, float(i), 5) for i in range(1, 101)]
    out = summarize(timings)
    assert out["n"] == 100.0
    assert out["total_p50"] == 51.0
    assert out["t2_p99"] == 99.0
    assert out["hits_mean"] == 5.0

"""Benchmark N–1 (SPEC §5.6): từ lúc CV vào đến lúc ``match_topk`` cập nhật, tách theo bước.

Hai phần:
1. **Đo thật từng bước CPU** trên ``--cvs`` CV lớp T (bản sao DB ``data/bench_n1.sqlite``):
   parse file PDF/DOCX, dựng và chuẩn hóa IR (IR oracle, nên không gồm embedding fallback),
   chấm với mọi JD đang mở và ghi top-K.
2. **Mô phỏng hàng đợi** 200 CV dồn trong một giờ cao điểm (Poisson) và trường hợp xấu nhất
   (cả 200 CV đến cùng lúc). Thời gian trích xuất lấy mẫu từ ``benchmarks/telemetry.jsonl``
   (prefill + decode đo thật khi chạy ``poe extract``); chưa có telemetry thì dùng độ trễ một
   request của bake-off và ghi rõ nguồn.

Kết quả: ``benchmarks/results/matching/n1.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sqlite3
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from benchmarks.capacity.results_io import write_json
from benchmarks.n1.simulate import (
    StageSamples,
    poisson_arrivals,
    simulate,
    stage_summary,
    summarize,
)
from benchmarks.report.md import Results, dig, items, num
from benchmarks.report.sections_perf import BAKEOFF, request_latency_s
from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import read_toml
from screening_matching.console import setup_cli_logging
from screening_matching.demo.prepare import forget_ir, t_layer_pool
from screening_matching.gen.oracle_cli import oracle_record
from screening_matching.ingestion.parse import parse_document
from screening_matching.ingestion.pipeline import DocInput, load_documents
from screening_matching.ingestion.store import save_ir
from screening_matching.matching.env import MatchEnv, load_env
from screening_matching.matching.n1 import match_cv
from screening_matching.repro.environment import probe_host
from screening_matching.skills.config import build_normalizer
from screening_matching.skills.normalizer import SkillNormalizer
from screening_matching.storage.connection import connect, copy_database
from screening_matching.typed_mapping import get_str

LOGGER = logging.getLogger(__name__)
PEAK_CVS = 200
PEAK_HOUR_S = 3600.0


def pick_cvs(conn: sqlite3.Connection, count: int, seed: int) -> list[str]:
    """CV lớp T có file gốc và ground truth, chọn có seed.

    Args:
        conn: Kết nối.
        count: Số CV.
        seed: Seed.

    Returns:
        Mã CV đã sắp xếp.
    """
    pool = t_layer_pool(conn)
    rng = random.Random(seed)  # noqa: S311 — chọn mẫu có seed
    return sorted(rng.sample(pool, min(count, len(pool))))


def measure_cpu_stages(
    conn: sqlite3.Connection,
    env: MatchEnv,
    normalizer: tuple[SkillNormalizer, str],
    docs: list[DocInput],
) -> dict[str, list[float]]:
    """Đo parse, chuẩn hóa và chấm + ghi của từng CV (tuần tự, như một CV vừa đến).

    Args:
        conn: Kết nối ghi (bản sao).
        env: Tài nguyên matching.
        normalizer: (bộ chuẩn hóa, hash cấu hình).
        docs: CV (file gốc).

    Returns:
        Bước → mẫu ms.
    """
    doc_ids = [doc.doc_id for doc in docs]
    profiles = dict(
        conn.execute(
            "SELECT cv_id, profile_json FROM gt_cv_profile"
            " WHERE cv_id IN (SELECT value FROM json_each(?))",
            (json.dumps(doc_ids),),
        ).fetchall()
    )
    stages: dict[str, list[float]] = {"parse": [], "normalize": [], "score_write": []}
    for doc in docs:
        doc_id = doc.doc_id
        started = time.perf_counter()
        parse_document(doc.path.read_bytes(), doc.mime)
        stages["parse"].append(_since(started))
        started = time.perf_counter()
        record = oracle_record(
            doc_id, json.loads(profiles[doc_id]), normalizer[0], ("n1", normalizer[1])
        )
        save_ir(conn, record)
        conn.commit()
        stages["normalize"].append(_since(started))
        started = time.perf_counter()
        match_cv(conn, env, doc_id, write=True)
        stages["score_write"].append(_since(started))
    return stages


def _since(started: float) -> float:
    """Mili giây từ ``started``."""
    return (time.perf_counter() - started) * 1000.0


def extract_samples(telemetry: Path, results: Results, model: str) -> tuple[list[float], int, str]:
    """Thời gian phục vụ của request trích xuất và số slot tương ứng.

    Args:
        telemetry: ``benchmarks/telemetry.jsonl``.
        results: Kết quả đo (dự phòng: bake-off).
        model: Model mặc định.

    Returns:
        (mẫu ms, số slot, nguồn).

    Raises:
        FileNotFoundError: Nếu chưa có cả telemetry lẫn bake-off.
    """
    samples: list[float] = []
    slots: Counter[int] = Counter()
    if telemetry.is_file():
        with telemetry.open(encoding="utf-8") as handle:
            for line in handle:
                record = json.loads(line)
                if record.get("gen_ai.request.model") == model and record.get("stage") == "extract":
                    samples.append(float(record["prefill_ms"]) + float(record["decode_ms"]))
                    slots[int(record["concurrency"])] += 1
    if samples:
        return samples, slots.most_common(1)[0][0], f"telemetry ({len(samples)} request)"
    latency = request_latency_s(results, model)
    parallel = [
        num(a, "arm", "parallel")
        for a in items(results.load(BAKEOFF), "arms")
        if dig(a, "arm", "model") == model
    ]
    if latency is None or not parallel or parallel[0] is None:
        msg = "chưa có telemetry hay bake-off cho model mặc định; chạy poe extract"
        raise FileNotFoundError(msg)
    return [latency * 1000.0], int(parallel[0]), f"{BAKEOFF} (ước tính TTFT p50 + output × TPOT)"


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--work-db", type=Path, default=Path("data/bench_n1.sqlite"))
    parser.add_argument("--cvs", type=int, default=PEAK_CVS)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()
    repo = find_repo_root()
    env = load_env(repo)
    model = get_str(read_toml(repo.configs / "extraction.toml"), "model")
    extract, slots, source = extract_samples(
        repo.root / "benchmarks/telemetry.jsonl", Results(repo.results), model
    )
    work = repo.root / args.work_db
    copy_database(repo.root / args.db, work)
    conn = connect(work)
    try:
        doc_ids = pick_cvs(conn, args.cvs, args.seed)
        forget_ir(conn, doc_ids)
        docs = load_documents(conn, (repo.root / args.db).parent, doc_ids)
        cpu = measure_cpu_stages(conn, env, build_normalizer(repo.configs, None), docs)
    finally:
        conn.close()
    samples = StageSamples(cpu["parse"], extract, cpu["normalize"], cpu["score_write"])
    rng = random.Random(args.seed)  # noqa: S311 — mô phỏng có seed
    scenarios = {
        "peak_hour_poisson": simulate(
            poisson_arrivals(PEAK_CVS, PEAK_HOUR_S, rng), samples, slots, rng
        ),
        "burst_all_at_once": simulate([0.0] * PEAK_CVS, samples, slots, rng),
    }
    body = {
        "host": asdict(probe_host()),
        "model": model,
        "slots": slots,
        "extract_source": source,
        "measured_cvs": len(doc_ids),
        "stages": stage_summary(samples),
        "scenarios": {name: summarize(traces) for name, traces in scenarios.items()},
    }
    write_json(repo.results / "matching/n1.json", body)
    LOGGER.info("ghi %s", repo.results / "matching/n1.json")


if __name__ == "__main__":
    main()

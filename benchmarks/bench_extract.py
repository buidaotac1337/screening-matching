"""Benchmark M2: bake-off model, ablation A0–A3 và kiểm tái lập (SPEC §5.1, §5.2, §5.9).

Chạy trên một bản sao của DB dữ liệu (``data/bench_extract.sqlite``) để các lần chạy thử không
ghi đè IR hiện hành của pipeline. Kết quả ghi ``benchmarks/results/extraction/<suite>.json``
sau mỗi arm, nên dừng giữa chừng vẫn giữ được phần đã đo.
"""

from __future__ import annotations

import argparse
import logging
import shutil
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from benchmarks.capacity.results_io import write_json
from benchmarks.extract.accuracy import load_truth
from benchmarks.extract.run import ArmInputs, ArmRun, arm_report, run_arm
from benchmarks.extract.sets import EvalConfig, dev_ids, golden_ids, load_eval_config
from screening_matching.console import setup_cli_logging
from screening_matching.ingestion.session import (
    Arm,
    embedding_service,
    load_extraction_config,
)
from screening_matching.llm.server import ServerStartError
from screening_matching.repro.environment import probe_host
from screening_matching.repro.run_context import load_run_context
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
SUITES = ("bakeoff", "ablation", "repro")
# Bốn arm của §5.2: (tên, grammar, prefix cache, prompt).
ABLATION_ARMS = (
    ("A0", False, False, "verbose"),
    ("A1", True, False, "verbose"),
    ("A2", True, True, "verbose"),
    ("A3", True, True, "compact"),
)

type Suite = Callable[[ArmInputs, EvalConfig, Path], None]


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=(*SUITES, "all"), default="all")
    parser.add_argument("--db", type=Path, default=Path("data/bench_extract.sqlite"))
    parser.add_argument("--source", type=Path, default=Path("data/mock_db.sqlite"))
    args = parser.parse_args()
    ctx = load_run_context()
    db = ctx.repo.root / args.db
    if not db.exists():
        shutil.copyfile(ctx.repo.root / args.source, db)
    config = load_eval_config(ctx.repo.configs / "eval.toml")
    out_dir = ctx.repo.results / "extraction"
    suites: dict[str, Suite] = {"bakeoff": bakeoff, "ablation": ablation, "repro": repro}
    chosen = SUITES if args.suite == "all" else (args.suite,)
    conn = connect(db)
    try:
        with embedding_service(ctx, out_dir / "logs") as embedder:
            inputs = ArmInputs(ctx, conn, db.parent, embedder, out_dir / "logs")
            for name in chosen:
                suites[name](inputs, config, out_dir / f"{name}.json")
    finally:
        conn.close()


def bakeoff(inputs: ArmInputs, config: EvalConfig, out: Path) -> None:
    """So các model trên tập dev ở cùng cấu hình (grammar + cache, prompt mặc định).

    Args:
        inputs: Đầu vào dùng chung.
        config: Cấu hình đánh giá.
        out: File kết quả.
    """
    ids = dev_ids(inputs.conn, config)
    truth = load_truth(inputs.conn, ids)
    prompt = load_extraction_config(inputs.ctx).prompt
    reports: list[dict[str, object]] = []
    for model_id in config.bakeoff_models:
        arm = Arm(
            model_id, "throughput", config.bakeoff_parallel, prompt, grammar=True, cache_prompt=True
        )
        try:
            reports.append(arm_report(run_arm(inputs, arm, ids), truth))
        except ServerStartError as error:
            LOGGER.warning("bỏ qua %s: %s", model_id, error)
            reports.append({"arm": {"model": model_id}, "error": str(error)[-500:]})
        _write(out, {"dev_cvs": len(ids), "arms": reports})


def ablation(inputs: ArmInputs, config: EvalConfig, out: Path) -> None:
    """Bốn arm A0–A3 × các mức song song, với model mặc định.

    Args:
        inputs: Đầu vào dùng chung.
        config: Cấu hình đánh giá.
        out: File kết quả.
    """
    ids = dev_ids(inputs.conn, config)[: config.ablation_cvs]
    truth = load_truth(inputs.conn, ids)
    model_id = load_extraction_config(inputs.ctx).model
    reports: list[dict[str, object]] = []
    for parallel in config.ablation_parallel:
        for name, grammar, cache, prompt in ABLATION_ARMS:
            arm = Arm(model_id, "throughput", parallel, prompt, grammar=grammar, cache_prompt=cache)
            reports.append({"name": name, **arm_report(run_arm(inputs, arm, ids), truth)})
            _write(out, {"cvs": len(ids), "arms": reports})


def repro(inputs: ArmInputs, config: EvalConfig, out: Path) -> None:
    """Chạy golden set lặp lại ở chế độ audit và throughput, so ``output_sha256`` (§5.9).

    Args:
        inputs: Đầu vào dùng chung.
        config: Cấu hình đánh giá.
        out: File kết quả.
    """
    ids = golden_ids(config)
    truth = load_truth(inputs.conn, ids)
    extraction = load_extraction_config(inputs.ctx)
    modes = {"audit": (1, False), "throughput": (config.repro_parallel, True)}
    result: dict[str, object] = {"golden_cvs": len(ids)}
    for mode, (parallel, cache) in modes.items():
        arm = Arm(
            extraction.model, mode, parallel, extraction.prompt, grammar=True, cache_prompt=cache
        )
        runs = [run_arm(inputs, arm, ids) for _ in range(config.repro_runs)]
        result[mode] = {
            "identical_output_rate": identical_rate(runs),
            "runs": [arm_report(run, truth) for run in runs],
        }
        _write(out, result)


def identical_rate(runs: list[ArmRun]) -> float:
    """Tỷ lệ CV có ``output_sha256`` giống nhau ở mọi lần chạy.

    Args:
        runs: Các lần chạy trên cùng tập CV.

    Returns:
        Tỷ lệ trong ``[0, 1]``.
    """
    hashes = [{item.doc_id: item.output_sha256 for item in run.outcomes} for run in runs]
    ids = set(hashes[0])
    same = sum(1 for doc_id in ids if len({run.get(doc_id) for run in hashes}) == 1)
    return round(same / len(ids), 4) if ids else 0.0


def _write(out: Path, body: dict[str, object]) -> None:
    """Ghi kết quả kèm thông tin máy."""
    write_json(out, {"host": asdict(probe_host()), **body})


if __name__ == "__main__":
    main()

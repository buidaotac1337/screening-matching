"""Đo năng lực M0 (SPEC §10.4): ``uv run python -m benchmarks.bench_capacity``.

Mỗi mục đo ghi số đo thô ra ``benchmarks/results/capacity/<mục>.json``; bước cuối luôn đọc lại
mọi số đo thô hiện có, nên có thể chạy từng mục riêng (``--only``) rồi gộp báo cáo sau.
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Final

from benchmarks.capacity.batched import run_batched
from benchmarks.capacity.extraction import run_extraction
from benchmarks.capacity.fts import run_fts
from benchmarks.capacity.plan import CapacityPlan, load_plan
from benchmarks.capacity.report import analyze, build_report, load_raw, log_summary, raw_path
from benchmarks.capacity.results_io import to_records, write_json
from benchmarks.capacity.vram import measure_vram
from screening_matching.console import setup_cli_logging
from screening_matching.repro.run_context import RunContext, assemble_manifest, load_run_context

LOGGER = logging.getLogger(__name__)
SECTIONS: Final = ("batched", "vram", "extraction", "fts")


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Đọc tham số dòng lệnh.

    Args:
        argv: Tham số (không gồm tên chương trình).

    Returns:
        Namespace chứa ``only`` (danh sách mục cần chạy, rỗng là không chạy mục nào).
    """
    parser = argparse.ArgumentParser(description="Đo năng lực M0 (SPEC §10.4).")
    parser.add_argument(
        "--only",
        nargs="*",
        choices=SECTIONS,
        default=list(SECTIONS),
        help="chỉ chạy các mục này; để trống để chỉ gộp lại báo cáo từ số đo đã có",
    )
    return parser.parse_args(argv)


def run_section(ctx: RunContext, plan: CapacityPlan, section: str) -> None:
    """Chạy một mục đo và ghi số đo thô.

    Args:
        ctx: Ngữ cảnh chạy.
        plan: Kế hoạch đo.
        section: Tên mục trong ``SECTIONS``.
    """
    raw_dir = ctx.repo.results / "capacity"
    log_dir = raw_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    LOGGER.info("== mục %s ==", section)
    if section == "batched":
        data: object = to_records(list(run_batched(ctx, plan.batched)))
    elif section == "vram":
        data = to_records(list(measure_vram(ctx, plan.vram, log_dir)))
    elif section == "extraction":
        data = to_records(list(run_extraction(ctx, plan.extraction, log_dir)))
    else:
        data = [asdict(run_fts(plan.fts, ctx.repo.data))]
    write_json(raw_path(raw_dir, section), data)


def model_manifests(ctx: RunContext, model_ids: list[str]) -> dict[str, object]:
    """Manifest (chế độ throughput) cho từng model có trong báo cáo.

    Args:
        ctx: Ngữ cảnh chạy.
        model_ids: Các model.

    Returns:
        Ánh xạ model → manifest.
    """
    profile = ctx.runtime.profile("throughput")
    # Model đã được băm lại khi chạy mục đo; ở đây chỉ ghi sha256 đã ghim.
    return {
        model_id: assemble_manifest(ctx, profile, model_id, verify_model=False)[0]
        for model_id in model_ids
    }


def main(argv: list[str] | None = None) -> int:
    """Chạy các mục đo được chọn, gộp báo cáo và in tóm tắt.

    Args:
        argv: Tham số dòng lệnh; mặc định lấy từ ``sys.argv``.

    Returns:
        Mã thoát ``0``.
    """
    setup_cli_logging()
    args = parse_args(sys.argv[1:] if argv is None else argv)
    ctx = load_run_context()
    plan = load_plan(ctx.repo.configs / "capacity.toml")
    for section in args.only:
        run_section(ctx, plan, section)
    raw = load_raw(ctx.repo.results / "capacity")
    analysis = analyze(raw, plan.budget)
    report = build_report(raw, analysis, plan.budget)
    models = sorted({row.model_id for row in raw.batched} | {s.model_id for s in raw.extraction})
    report["manifests"] = model_manifests(ctx, models)
    report["created_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    target = ctx.repo.results / "capacity.json"
    write_json(target, report)
    log_summary(raw, analysis, plan.budget)
    LOGGER.info("đã ghi %s", target)
    return 0


if __name__ == "__main__":
    sys.exit(main())

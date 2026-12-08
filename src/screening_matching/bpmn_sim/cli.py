"""Chạy kịch bản end-to-end của BPMN simulator ở chế độ replay: ``uv run poe bpmn``.

Làm việc trên bản sao DB chính (``data/bpmn_demo.sqlite``) để IR replay không lẫn vào kết quả
trích xuất thật. Ghi báo cáo vào ``benchmarks/results/bpmn/e2e.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from screening_matching.bpmn_sim.clock import Clock, ManualClock
from screening_matching.bpmn_sim.config import SchedulerConfig, load_scheduler_config
from screening_matching.bpmn_sim.definitions import load_processes
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.handlers import (
    ExtractBackend,
    FlakyBackend,
    ReplayBackend,
    WorkerDeps,
    build_handlers,
)
from screening_matching.bpmn_sim.recruiter_mock import RecruiterMock
from screening_matching.bpmn_sim.runner import Runner
from screening_matching.bpmn_sim.scenario import pick_plan, run_scenario
from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.matching.env import load_env
from screening_matching.skills.config import build_normalizer
from screening_matching.storage.connection import connect, copy_database

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Runtime:
    """Engine và runner đã nối dây.

    Attributes:
        engine: Engine.
        runner: Runner.
        scheduler: Cấu hình bộ lập lịch.
    """

    engine: Engine
    runner: Runner
    scheduler: SchedulerConfig


def build_runtime(
    conn: sqlite3.Connection,
    state_db: Path,
    clock: Clock,
    backend: ExtractBackend,
    *,
    recruiter: bool = True,
) -> Runtime:
    """Nối engine, handler, recruiter mock và runner.

    Args:
        conn: Kết nối ghi DB chính.
        state_db: File trạng thái BPMN.
        clock: Đồng hồ.
        backend: Backend trích xuất.
        recruiter: Gắn recruiter mock.

    Returns:
        Runtime.
    """
    repo = find_repo_root()
    scheduler = load_scheduler_config(repo.configs)
    engine = Engine(state_db, load_processes(), clock, scheduler.engine)
    deps = WorkerDeps(conn, load_env(repo), backend, engine)
    handlers = build_handlers(deps, scheduler.topics.extract_priority)
    mock = RecruiterMock(engine, conn, scheduler.recruiter) if recruiter else None
    runner = Runner(engine, handlers, scheduler.topics, scheduler.engine.retry_timeout_s, mock)
    return Runtime(engine, runner, scheduler)


def replay_backend(configs: Path) -> ReplayBackend:
    """Backend IR dựng sẵn từ ground truth.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Backend.
    """
    normalizer, digest = build_normalizer(configs, None)
    return ReplayBackend(normalizer, ("replay", digest))


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--work-db", type=Path, default=Path("data/bpmn_demo.sqlite"))
    parser.add_argument("--state-db", type=Path, default=Path("data/bpmn_state.sqlite"))
    parser.add_argument("--cvs", type=int, default=20)
    parser.add_argument("--seed", type=int, default=20261209)
    args = parser.parse_args()
    repo = find_repo_root()
    work = repo.root / args.work_db
    copy_database(repo.root / args.db, work)
    state = repo.root / args.state_db
    for suffix in ("", "-wal", "-shm"):
        state.with_name(state.name + suffix).unlink(missing_ok=True)
    conn = connect(work)
    clock = ManualClock(datetime(2026, 12, 1, 8, tzinfo=UTC))
    try:
        plan = pick_plan(conn, args.seed, args.cvs)
        backend = FlakyBackend(replay_backend(repo.configs), permanent=frozenset({plan.broken_cv}))
        runtime = build_runtime(conn, state, clock, backend)
        backend.transient[plan.flaky_cv] = runtime.scheduler.engine.default_retries
        report = run_scenario(runtime.engine, runtime.runner, clock, plan)
        runtime.engine.close()
    finally:
        conn.close()
    out = repo.results / "bpmn" / "e2e.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "seed": args.seed,
        "plan": asdict(plan),
        **{name: asdict(step) for name, step in report.steps.items()},
    }
    out.write_bytes(json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8"))
    for name, step in report.steps.items():
        LOGGER.info("%s: %s", name, step.counts)
    LOGGER.info("ghi %s", out)


if __name__ == "__main__":
    main()

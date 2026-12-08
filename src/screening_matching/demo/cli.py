"""Chạy demo: ``uv run poe demo [--backend replay|llm] [--recruiter-mock]`` rồi mở http://127.0.0.1:8000.

Sao chép DB chính sang ``data/demo.sqlite``, đưa về trạng thái đầu ngày theo kịch bản, dựng
engine BPMN với đồng hồ tua nhanh (đang dừng) và phục vụ API + UI tĩnh (``ui/dist``) trong một
tiến trình. Kịch bản bắt đầu khi UI gọi ``POST /demo/scenario``.
"""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import uvicorn

from screening_matching.api.app import create_app
from screening_matching.api.state import GT_ENV
from screening_matching.bpmn_sim.cli import replay_backend
from screening_matching.bpmn_sim.clock import ScaledClock
from screening_matching.bpmn_sim.config import load_scheduler_config
from screening_matching.bpmn_sim.definitions import load_processes
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.handlers import ExtractBackend, FlakyBackend, LlmBackend
from screening_matching.config.paths import RepoPaths, find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.demo.prepare import prepare_one_day, t_layer_pool
from screening_matching.demo.scenario import DemoConfig, OneDayPlan, load_demo_config, one_day
from screening_matching.demo.session import DemoSession, SessionWiring
from screening_matching.ingestion.extractor import ExtractSettings, LlamaExtractor
from screening_matching.ingestion.session import (
    Arm,
    embedding_service,
    llm_service,
    load_extraction_config,
    prepare_run,
)
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.repro.run_context import load_run_context
from screening_matching.storage.connection import connect, copy_database

LOGGER = logging.getLogger(__name__)


def prepare_work_db(repo: RepoPaths, source: Path, config: DemoConfig) -> OneDayPlan:
    """Sao chép DB và dựng kịch bản trên bản sao.

    Args:
        repo: Đường dẫn repo.
        source: DB chính.
        config: Cấu hình demo.

    Returns:
        Kịch bản.
    """
    work = repo.root / config.work_db
    copy_database(source, work)
    conn = connect(work)
    try:
        plan = one_day(t_layer_pool(conn), sorted(load_open_jds(conn)), config.one_day, config.seed)
        dropped = prepare_one_day(conn, plan, config.unextracted_share, config.seed)
    finally:
        conn.close()
    LOGGER.info(
        "kịch bản: %d CV mới, JD %s, %d CV kho cũ chưa có IR",
        len(plan.new_cvs),
        plan.jd_id,
        dropped,
    )
    return plan


@contextmanager
def llm_backend(data_root: Path, slots: int) -> Iterator[ExtractBackend]:
    """Khởi động llama-server và embedding server, trả backend trích xuất thật.

    Args:
        data_root: Thư mục chứa file gốc.
        slots: Số slot (bằng số worker GPU).

    Yields:
        Backend.
    """
    ctx = load_run_context()
    config = load_extraction_config(ctx)
    profile = ctx.runtime.profile("throughput")
    arm = Arm(
        config.model,
        "throughput",
        slots,
        config.prompt,
        grammar=True,
        cache_prompt=profile.cache_prompt,
    )
    log_dir = ctx.repo.results / "logs"
    with embedding_service(ctx, log_dir) as embedder, llm_service(ctx, arm, log_dir) as url:
        prepared = prepare_run(ctx, arm, embedder)
        settings = ExtractSettings(
            system=prepared.system,
            schema=prepared.spec.schema,
            sampling=ctx.runtime.sampling,
            cache_prompt=arm.cache_prompt,
            workers=1,
        )
        yield LlmBackend(data_root, LlamaExtractor(url, settings), prepared.spec)


@contextmanager
def chosen_backend(
    kind: str, repo: RepoPaths, data_root: Path, slots: int
) -> Iterator[ExtractBackend]:
    """Backend theo lựa chọn dòng lệnh.

    Args:
        kind: ``replay`` hoặc ``llm``.
        repo: Đường dẫn repo.
        data_root: Thư mục chứa file gốc.
        slots: Số slot GPU.

    Yields:
        Backend.
    """
    if kind == "replay":
        yield replay_backend(repo.configs)
        return
    with llm_backend(data_root, slots) as backend:
        yield backend


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--backend", choices=("replay", "llm"), default="replay")
    parser.add_argument("--recruiter-mock", action="store_true", help="Tự duyệt thay người dùng")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    repo = find_repo_root()
    config = load_demo_config(repo.configs)
    scheduler = load_scheduler_config(repo.configs)
    plan = prepare_work_db(repo, repo.root / args.db, config)
    state_db = repo.root / config.state_db
    for suffix in ("", "-wal", "-shm"):
        Path(f"{state_db}{suffix}").unlink(missing_ok=True)
    clock = ScaledClock(config.origin, 0.0)
    engine = Engine(state_db, load_processes(), clock, scheduler.engine)
    slots = scheduler.topics.extract_slots
    os.environ[GT_ENV] = "1"
    with chosen_backend(args.backend, repo, (repo.root / args.db).parent, slots) as inner:
        flaky = FlakyBackend(inner, permanent=frozenset({plan.broken_cv}))
        flaky.transient[plan.flaky_cv] = scheduler.engine.default_retries
        wiring = SessionWiring(
            repo.root / config.work_db,
            load_env(repo),
            scheduler,
            flaky,
            replay=args.backend == "replay",
            recruiter_mock=args.recruiter_mock,
        )
        session = DemoSession(engine, clock, config, plan, wiring)
        app = create_app(repo.root / config.work_db, engine, session, repo.root / "ui" / "dist")
        LOGGER.info("demo ở http://%s:%d (chế độ %s)", args.host, args.port, args.backend)
        try:
            uvicorn.run(app, host=args.host, port=args.port, log_level="warning", access_log=False)
        finally:
            session.close()
            engine.close()


if __name__ == "__main__":
    main()

"""Kiểm thử chế độ demo M7: kịch bản, rate gate, phiên chạy nền và các endpoint cho UI."""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from screening_matching.api.app import create_app
from screening_matching.api.events import read_events
from screening_matching.bpmn_sim.cli import replay_backend
from screening_matching.bpmn_sim.clock import ManualClock, ScaledClock
from screening_matching.bpmn_sim.config import load_scheduler_config
from screening_matching.bpmn_sim.definitions import load_processes
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.handlers import FlakyBackend
from screening_matching.config.paths import find_repo_root
from screening_matching.demo.gate import RateGate
from screening_matching.demo.prepare import prepare_one_day, t_layer_pool
from screening_matching.demo.scenario import (
    CV_ARRIVED,
    JD_OPENED,
    WEIGHTS_CHANGED,
    load_demo_config,
    one_day,
)
from screening_matching.demo.session import DemoSession, SessionWiring
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from tests.gen_helpers import fonts_available, run_generation

T_CVS = 8
NEW_CVS = 4
DEADLINE_S = 60.0


def test_one_day_plan_is_seeded_and_ordered() -> None:
    """Kịch bản tái lập theo seed, sắp theo thời gian, có đủ ba loại hành động."""
    settings = load_demo_config(find_repo_root().configs).one_day
    pool = [f"cv-t-{i:05d}" for i in range(500)]
    plan = one_day(pool, ["jd-1", "jd-2"], settings, seed=3)
    again = one_day(pool, ["jd-1", "jd-2"], settings, seed=3)
    kinds = [action.kind for action in plan.actions]
    assert plan == again
    assert [a.at_s for a in plan.actions] == sorted(a.at_s for a in plan.actions)
    assert kinds.count(CV_ARRIVED) == settings.new_cvs
    assert kinds.count(JD_OPENED) == kinds.count(WEIGHTS_CHANGED) == 1
    arrivals = [a.ref for a in plan.actions if a.kind == CV_ARRIVED]
    assert arrivals[:2] == [plan.flaky_cv, plan.broken_cv]


def test_rate_gate_follows_simulated_time() -> None:
    """Token tích lũy theo giờ mô phỏng, không vượt sức chứa, trả lại được."""
    clock = ManualClock(datetime(2026, 12, 1, tzinfo=UTC))
    gate = RateGate(clock, rate_per_min=6.0, capacity=4)
    assert gate.take(4) == 0
    clock.advance(timedelta(seconds=30))
    assert gate.take(4) == 3
    clock.advance(timedelta(minutes=10))
    assert gate.take(10) == 4
    gate.refund(2)
    assert gate.take(10) == 2


@pytest.mark.skipif(not fonts_available(), reason="cần font Arial để render CV lớp T")
def test_demo_session_runs_one_day(tmp_path: Path) -> None:
    """Một ngày tua nhanh chạy hết; đổi trọng số không tạo job trích xuất; API phục vụ UI."""
    conn, _, _ = run_generation(tmp_path, GenerationPlan(60, T_CVS, 1, 68))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    load_env(repo).indexer().rebuild(conn)
    base = load_demo_config(repo.configs)
    config = replace(
        base,
        speed=86_400.0 / 2,  # một ngày trong 2 giây
        one_day=replace(base.one_day, new_cvs=NEW_CVS),
    )
    plan = one_day(t_layer_pool(conn), sorted(load_open_jds(conn)), config.one_day, config.seed)
    prepare_one_day(conn, plan, 0.5, config.seed)
    conn.close()
    scheduler = load_scheduler_config(repo.configs)
    clock = ScaledClock(config.origin, 0.0)
    engine = Engine(tmp_path / "state.sqlite", load_processes(), clock, scheduler.engine)
    backend = FlakyBackend(replay_backend(repo.configs), permanent=frozenset({plan.broken_cv}))
    backend.transient[plan.flaky_cv] = scheduler.engine.default_retries
    wiring = SessionWiring(
        tmp_path / "mock.sqlite", load_env(repo), scheduler, backend, replay=True
    )
    session = DemoSession(engine, clock, config, plan, wiring)
    client = TestClient(create_app(tmp_path / "mock.sqlite", engine, session))
    try:
        status = client.post("/demo/scenario").json()
        assert status["started"] is True
        deadline = time.monotonic() + DEADLINE_S
        while time.monotonic() < deadline:
            status = client.get("/demo/status").json()
            if (
                status["actions_applied"] == status["actions_total"]
                and status["elapsed_s"] > 86_400
            ):
                break
            time.sleep(0.2)
        client.post("/demo/clock", json={"paused": True})
        time.sleep(0.3)
        metrics = client.get("/ops/metrics").json()
        funnel = client.get(f"/jds/{plan.jd_id}/funnel").json()
        cv_file = client.get(f"/cvs/{plan.new_cvs[0]}/file")
        kinds = {kind for _, kind, _ in read_events(engine, 0)}
    finally:
        session.close()
        engine.close()
    assert status["mode"] == "replay"
    assert status["rescore"]["extraction_jobs_added"] == 0
    assert {"instance_started", "job_dead", "bpmn_error", "demo_rescored"} <= kinds
    assert metrics["queues"]["dead_letter"][0]["business_key"] == plan.flaky_cv
    assert [tier["tier"] for tier in funnel["tiers"]] == ["T0", "T1", "T2", "T3"]
    assert cv_file.status_code == 200
    assert cv_file.content[:4] in {b"%PDF", b"PK\x03\x04"}

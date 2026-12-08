"""Phiên demo: engine BPMN với đồng hồ tua nhanh, worker chạy nền và kịch bản theo giờ mô phỏng.

Luồng:
- Một luồng CPU: áp hành động kịch bản tới hạn, timer, topic N–1/phễu/M–N, recruiter mock (nếu
  bật), chấm lại khi đổi trọng số.
- Worker GPU: chế độ LLM có một luồng cho mỗi slot (mỗi luồng lấy một job, như External Worker);
  chế độ replay có một luồng, bị giới hạn bởi ``RateGate`` theo R đo được để hàng đợi trông như
  khi chạy GPU thật.

Mỗi luồng mở kết nối SQLite riêng tới bản sao DB; engine dùng chung (đã có khóa).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from screening_matching.bpmn_sim.clock import ScaledClock
from screening_matching.bpmn_sim.config import SchedulerConfig
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.handlers import ExtractBackend, WorkerDeps, build_handlers
from screening_matching.bpmn_sim.recruiter_mock import RecruiterMock
from screening_matching.bpmn_sim.runner import Runner
from screening_matching.bpmn_sim.scenario import NEW_TOPIC
from screening_matching.demo.gate import RateGate
from screening_matching.demo.scenario import (
    CV_ARRIVED,
    JD_OPENED,
    WEIGHTS_CHANGED,
    Action,
    DemoConfig,
    OneDayPlan,
)
from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import run_funnel
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
IDLE_S = 0.1
BUSY_S = 0.01


@dataclass(frozen=True, slots=True)
class SessionWiring:
    """Phụ thuộc của phiên demo.

    Attributes:
        work_db: Bản sao DB chính.
        env: Tài nguyên matching ban đầu.
        scheduler: Cấu hình bộ lập lịch.
        backend: Backend trích xuất.
        replay: Chạy bằng IR dựng sẵn (UI gắn nhãn "replay").
        recruiter_mock: Tự duyệt task thay cho người dùng.
    """

    work_db: Path
    env: MatchEnv
    scheduler: SchedulerConfig
    backend: ExtractBackend
    replay: bool
    recruiter_mock: bool = False


class DemoSession:
    """Một lần chạy kịch bản "Một ngày làm việc"."""

    def __init__(
        self,
        engine: Engine,
        clock: ScaledClock,
        config: DemoConfig,
        plan: OneDayPlan,
        wiring: SessionWiring,
    ) -> None:
        """Giữ tham chiếu; chưa chạy gì cho tới ``start``.

        Args:
            engine: Engine (dùng ``clock``).
            clock: Đồng hồ tua nhanh, đang dừng (hệ số 0).
            config: Cấu hình demo.
            plan: Kịch bản.
            wiring: Phụ thuộc.
        """
        self.engine, self.clock, self.config, self.plan, self.wiring = (
            engine,
            clock,
            config,
            plan,
            wiring,
        )
        self.env = wiring.env
        self.origin = clock.now()
        self.paused = False
        self.started = False
        self.applied = 0
        self.rescore: dict[str, object] | None = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        slots = wiring.scheduler.topics.extract_slots
        self._gate = (
            RateGate(clock, config.replay_rate_cv_per_min, slots) if wiring.replay else None
        )

    def start(self) -> None:
        """Bật đồng hồ và các worker (gọi một lần)."""
        if self.started:
            return
        self.started = True
        self.clock.set_factor(self.config.speed)
        workers = 1 if self.wiring.replay else self.wiring.scheduler.topics.extract_slots
        targets: list[tuple[str, Callable[[], None]]] = [("demo-cpu", self._cpu_loop)]
        targets += [
            (f"demo-gpu-{i}", self._gpu_loop_for(f"worker-gpu-{i}")) for i in range(workers)
        ]
        for name, target in targets:
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self._threads.append(thread)

    def set_clock(
        self,
        *,
        speed: float | None = None,
        paused: bool | None = None,
        jump_s: float | None = None,
    ) -> None:
        """Điều khiển đồng hồ.

        Args:
            speed: Hệ số tua mới.
            paused: Dừng/chạy (dừng cả đồng hồ lẫn worker).
            jump_s: Nhảy tới trước bao nhiêu giây mô phỏng (ví dụ tới mốc timer).
        """
        if paused is not None:
            self.paused = paused
        if speed is not None and speed > 0:
            self.config = replace(self.config, speed=speed)
        if self.started:
            self.clock.set_factor(0.0 if self.paused else self.config.speed)
        if jump_s:
            self.clock.jump(timedelta(seconds=jump_s))

    def status(self) -> dict[str, object]:
        """Trạng thái cho UI.

        Returns:
            Trạng thái.
        """
        now = self.clock.now()
        upcoming = self.plan.actions[self.applied : self.applied + 1]
        return {
            "mode": "replay" if self.wiring.replay else "llm",
            "started": self.started,
            "paused": self.paused,
            "speed": self.config.speed,
            "sim_time": now.isoformat(),
            "elapsed_s": round((now - self.origin).total_seconds(), 1),
            "actions_applied": self.applied,
            "actions_total": len(self.plan.actions),
            "next_action": None if not upcoming else _action_json(upcoming[0]),
            "plan": {
                "jd_id": self.plan.jd_id,
                "flaky_cv": self.plan.flaky_cv,
                "broken_cv": self.plan.broken_cv,
            },
            "rescore": self.rescore,
            "workers_alive": sum(thread.is_alive() for thread in self._threads),
        }

    def close(self) -> None:
        """Dừng worker."""
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=5)

    def _runner(self, conn: sqlite3.Connection, *, cpu: bool) -> Runner:
        """Runner dùng kết nối của luồng gọi."""
        deps = WorkerDeps(conn, self.env, self.wiring.backend, self.engine)
        scheduler = self.wiring.scheduler
        mock = (
            RecruiterMock(self.engine, conn, scheduler.recruiter)
            if cpu and self.wiring.recruiter_mock
            else None
        )
        handlers = build_handlers(deps, scheduler.topics.extract_priority)
        return Runner(
            self.engine, handlers, scheduler.topics, scheduler.engine.retry_timeout_s, mock
        )

    def _cpu_loop(self) -> None:
        """Luồng CPU."""
        conn = connect(self.wiring.work_db)
        runner = self._runner(conn, cpu=True)
        try:
            while not self._stop.is_set():
                if self.paused:
                    time.sleep(IDLE_S)
                    continue
                work = self._apply_due(runner, conn)
                work += runner.step_cpu()
                time.sleep(BUSY_S if work else IDLE_S)
        finally:
            conn.close()

    def _gpu_loop_for(self, worker_id: str) -> Callable[[], None]:
        """Luồng GPU cho một worker."""

        def loop() -> None:
            conn = connect(self.wiring.work_db)
            runner = self._runner(conn, cpu=False)
            slots = self.wiring.scheduler.topics.extract_slots
            try:
                while not self._stop.is_set():
                    limit = 0 if self.paused else (self._gate.take(slots) if self._gate else 1)
                    done = runner.extract_batch(worker_id, limit) if limit else 0
                    if self._gate is not None and done < limit:
                        self._gate.refund(limit - done)
                    time.sleep(BUSY_S if done else IDLE_S)
            finally:
                conn.close()

        return loop

    def _apply_due(self, runner: Runner, conn: sqlite3.Connection) -> int:
        """Áp mọi hành động kịch bản đã tới hạn."""
        elapsed = (self.clock.now() - self.origin).total_seconds()
        applied = 0
        while (
            self.applied < len(self.plan.actions)
            and self.plan.actions[self.applied].at_s <= elapsed
        ):
            action = self.plan.actions[self.applied]
            if action.kind == CV_ARRIVED:
                self.engine.start(
                    "cv_ingestion", {"docId": action.ref, "extractTopic": NEW_TOPIC}, action.ref
                )
            elif action.kind == JD_OPENED:
                self.engine.start("jd_screening", {"jdId": action.ref}, action.ref)
            elif action.kind == WEIGHTS_CHANGED:
                self._rescore(runner, conn)
            self.applied += 1
            applied += 1
        return applied

    def _rescore(self, runner: Runner, conn: sqlite3.Connection) -> None:
        """Bước 5: đổi trọng số rồi chấm lại T2 mọi JD; không tạo job trích xuất nào."""
        old, new = self.env.config.weights, self.config.one_day.weights
        weights = replace(
            old,
            version=f"{old.version}-demo",
            must_have=new.get("must_have", old.must_have),
            nice_to_have=new.get("nice_to_have", old.nice_to_have),
            years=new.get("years", old.years),
            seniority=new.get("seniority", old.seniority),
            location=new.get("location", old.location),
        )
        self.env = replace(self.env, config=replace(self.env.config, weights=weights))
        before = self._extraction_jobs()
        started = time.perf_counter()
        reports = run_funnel(conn, self.env, load_open_jds(conn))
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self.rescore = {
            "jds": len(reports),
            "rescore_ms": round(elapsed_ms, 1),
            "extraction_jobs_added": self._extraction_jobs() - before,
            "weights": dict(self.config.one_day.weights),
        }
        self.engine.note("demo_rescored", **self.rescore)
        runner.handlers = self._runner(conn, cpu=True).handlers

    def _extraction_jobs(self) -> int:
        """Số job trích xuất đã tạo (để chứng minh đổi trọng số không trích xuất lại)."""
        with self.engine.lock:
            row = self.engine.conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE topic LIKE 'cv-extract-%'"
            ).fetchone()
        return int(row[0])


def _action_json(action: Action) -> dict[str, object]:
    """Hành động dạng JSON."""
    return {"at_s": round(action.at_s, 1), "kind": action.kind, "ref": action.ref}

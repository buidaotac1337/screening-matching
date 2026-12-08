"""Kịch bản end-to-end của M5, tái lập bằng seed (dùng lại cho demo "Một ngày làm việc").

Các bước: CV mới đổ vào → mở một JD (phễu + lazy) → recruiter duyệt → timer kích hoạt M–N →
recruiter duyệt → một job lỗi tạm thời vào dead-letter rồi được đưa lại hàng đợi → một job lỗi
nghiệp vụ đi theo boundary error tới task "xử lý thủ công".
"""

from __future__ import annotations

import random
import sqlite3
import time
from dataclasses import dataclass
from datetime import timedelta

from screening_matching.bpmn_sim.clock import ManualClock
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.runner import Runner
from screening_matching.bpmn_sim.task_store import open_tasks

NEW_TOPIC = "cv-extract-new"
MANUAL_NODE = "manualReview"


@dataclass(frozen=True, slots=True)
class ScenarioPlan:
    """Tham số kịch bản.

    Attributes:
        seed: Seed chọn CV và JD.
        new_cvs: Số CV mới đổ vào.
        flaky_cv: CV lỗi tạm thời đủ số lần để vào dead-letter.
        broken_cv: CV lỗi nghiệp vụ (đi boundary error).
        jd_id: JD được mở.
    """

    seed: int
    new_cvs: list[str]
    flaky_cv: str
    broken_cv: str
    jd_id: str


def pick_plan(conn: sqlite3.Connection, seed: int, count: int) -> ScenarioPlan:
    """Chọn CV chưa có IR và một JD đang mở, có seed.

    Args:
        conn: Kết nối DB chính.
        seed: Seed.
        count: Số CV mới (tối thiểu 3: cần một CV lỗi tạm thời và một CV lỗi nghiệp vụ).

    Returns:
        Kế hoạch.

    Raises:
        ValueError: Nếu không đủ CV hoặc không có JD đang mở.
    """
    pool = [
        row[0]
        for row in conn.execute(
            "SELECT doc_id FROM documents WHERE kind = 'cv' AND doc_id LIKE 'cv-t-%'"
            " AND doc_id NOT IN (SELECT doc_id FROM ir_scoring) ORDER BY doc_id"
        )
    ]
    jds = [r[0] for r in conn.execute("SELECT jd_id FROM jd_requirements WHERE status = 'open'")]
    minimum = 3
    if len(pool) < max(count, minimum) or not jds:
        msg = f"cần ≥{max(count, minimum)} CV chưa có IR và một JD mở"
        raise ValueError(msg)
    rng = random.Random(seed)  # noqa: S311 — chọn mẫu có seed, không dùng cho mật mã
    chosen = sorted(rng.sample(pool, max(count, minimum)))
    return ScenarioPlan(seed, chosen, chosen[0], chosen[1], rng.choice(sorted(jds)))


Counts = dict[str, dict[str, int]]


@dataclass(frozen=True, slots=True)
class StepResult:
    """Số đo một bước của kịch bản.

    Attributes:
        wall_ms: Thời gian thật.
        steps: Số vòng runner.
        action: Thao tác đã làm (ghi vào báo cáo).
        counts: Instance, job, task theo trạng thái sau bước.
    """

    wall_ms: float
    steps: int
    action: object
    counts: Counts


@dataclass(slots=True)
class ScenarioReport:
    """Kết quả từng bước để kiểm và ghi JSON.

    Attributes:
        steps: Tên bước → số đo.
    """

    steps: dict[str, StepResult]


def run_scenario(
    engine: Engine, runner: Runner, clock: ManualClock, plan: ScenarioPlan
) -> ScenarioReport:
    """Chạy kịch bản trên engine với đồng hồ tay.

    Args:
        engine: Engine.
        runner: Runner (đã gắn recruiter mock).
        clock: Đồng hồ tay của engine.
        plan: Kế hoạch.

    Returns:
        Báo cáo.
    """
    report = ScenarioReport({})

    def measure(name: str, action: object) -> None:
        started = time.perf_counter()
        steps = runner.run_until_idle(clock)
        wall_ms = round((time.perf_counter() - started) * 1000, 1)
        report.steps[name] = StepResult(wall_ms, steps, action, status_counts(engine))

    for doc_id in plan.new_cvs:
        engine.start("cv_ingestion", {"docId": doc_id, "extractTopic": NEW_TOPIC}, doc_id)
    measure("new_cvs", len(plan.new_cvs))
    engine.start("jd_screening", {"jdId": plan.jd_id}, plan.jd_id)
    measure("open_jd", plan.jd_id)
    cycle = engine.processes["batch_assignment"].timer_cycle or timedelta(days=1)
    clock.advance(cycle)
    measure("timer_assignment", str(cycle))
    dead = [
        row[0]
        for row in engine.conn.execute("SELECT id FROM jobs WHERE status = 'dead' ORDER BY id")
    ]
    for job_id in dead:
        engine.retry_dead(job_id)
    measure("retry_dead_letter", dead)
    manual = open_tasks(engine.conn, MANUAL_NODE)
    for task in manual:
        engine.complete_task(task.id, {"resolution": "skipped", "reviewer": "ops"})
    measure("manual_review", [task.id for task in manual])
    return report


def status_counts(engine: Engine) -> Counts:
    """Số instance, job và task theo trạng thái.

    Args:
        engine: Engine.

    Returns:
        Bộ đếm.
    """
    with engine.lock:
        conn = engine.conn
        instances = dict(
            conn.execute(
                "SELECT status, COUNT(*) FROM process_instances GROUP BY status"
            ).fetchall()
        )
        jobs = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
        tasks = dict(
            conn.execute("SELECT status, COUNT(*) FROM user_tasks GROUP BY status").fetchall()
        )
    return {"instances": instances, "jobs": jobs, "tasks": tasks}

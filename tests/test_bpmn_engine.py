"""Kiểm tra engine BPMN: đọc process, chạy token, retry, dead-letter, boundary error, timer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from screening_matching.bpmn_sim.clock import ManualClock
from screening_matching.bpmn_sim.config import EngineSettings, TopicSettings
from screening_matching.bpmn_sim.definitions import DefinitionError, load_processes, parse_duration
from screening_matching.bpmn_sim.engine import Engine, LockedJob
from screening_matching.bpmn_sim.flow import EngineError
from screening_matching.bpmn_sim.runner import Runner
from screening_matching.bpmn_sim.store import get_instance
from screening_matching.bpmn_sim.task_store import open_tasks
from screening_matching.bpmn_sim.worker import Handler

SETTINGS = EngineSettings(
    "unused", lock_duration_s=60, default_retries=3, retry_timeout_s=30, http_timeout_s=5
)
START = datetime(2026, 12, 1, 8, tzinfo=UTC)


def _engine(tmp_path: Path) -> tuple[Engine, ManualClock]:
    """Engine mới trên file tạm với đồng hồ tay."""
    clock = ManualClock(START)
    return Engine(tmp_path / "state.sqlite", load_processes(), clock, SETTINGS), clock


def _ingest(engine: Engine, doc_id: str, topic: str = "cv-extract-new") -> str:
    """Khởi tạo một instance cv_ingestion."""
    return engine.start("cv_ingestion", {"docId": doc_id, "extractTopic": topic}, doc_id)


def test_processes_parse_with_expression_topic_and_timer() -> None:
    """Ba process đọc được; topic trích xuất là biểu thức; timer 24 giờ; boundary gắn đúng."""
    processes = load_processes()
    assert set(processes) == {"cv_ingestion", "jd_screening", "batch_assignment"}
    ingestion = processes["cv_ingestion"]
    assert ingestion.topic_for("extract", {"extractTopic": "cv-extract-lazy"}) == "cv-extract-lazy"
    assert ingestion.boundaries == {"extract": "extractError"}
    assert processes["batch_assignment"].timer_cycle == timedelta(hours=24)
    assert parse_duration("P1DT2H") == timedelta(days=1, hours=2)
    with pytest.raises(DefinitionError):
        parse_duration("R5")


def test_happy_path_and_idempotent_start(tmp_path: Path) -> None:
    """Trích xuất rồi N–1 rồi kết thúc; cùng business key không tạo instance thứ hai."""
    engine, _ = _engine(tmp_path)
    instance = _ingest(engine, "cv-1")
    assert _ingest(engine, "cv-1") == instance
    [job] = engine.acquire("cv-extract-new", "w", 5)
    engine.complete(job.job.id, "w", {"idempotency_key": "k1"})
    [match] = engine.acquire("cv-match-n1", "w", 5)
    assert match.variables["idempotency_key"] == "k1"
    engine.complete(match.job.id, "w", {})
    assert get_instance(engine.conn, instance).status == "completed"
    assert _ingest(engine, "cv-1") != instance


def test_retries_then_dead_letter_then_requeue(tmp_path: Path) -> None:
    """Lỗi tạm thời chờ retry; hết lượt thì vào dead-letter, instance thành incident."""
    engine, clock = _engine(tmp_path)
    instance = _ingest(engine, "cv-2")
    for remaining in (2, 1, 0):
        [job] = engine.acquire("cv-extract-new", "w", 1)
        engine.fail(job.job.id, "w", "timeout", remaining, 30)
        assert engine.acquire("cv-extract-new", "w", 1) == []
        clock.advance(timedelta(seconds=30))
    assert get_instance(engine.conn, instance).status == "incident"
    dead = engine.conn.execute("SELECT id FROM jobs WHERE status = 'dead'").fetchone()[0]
    engine.retry_dead(dead)
    assert get_instance(engine.conn, instance).status == "active"
    assert len(engine.acquire("cv-extract-new", "w", 1)) == 1


def test_bpmn_error_goes_to_manual_task(tmp_path: Path) -> None:
    """Lỗi nghiệp vụ đi theo boundary error tới task xử lý thủ công."""
    engine, _ = _engine(tmp_path)
    instance = _ingest(engine, "cv-3")
    [job] = engine.acquire("cv-extract-new", "w", 1)
    engine.bpmn_error(job.job.id, "w", "EXTRACT_FAILED", {})
    [task] = open_tasks(engine.conn)
    assert task.node_id == "manualReview"
    engine.complete_task(task.id, {"resolution": "skipped"})
    assert get_instance(engine.conn, instance).status == "completed"
    with pytest.raises(EngineError):
        engine.complete_task(task.id, {})


def test_lock_ownership_and_expiry(tmp_path: Path) -> None:
    """Worker khác không complete được; khóa quá hạn thì worker khác lấy lại."""
    engine, clock = _engine(tmp_path)
    _ingest(engine, "cv-4")
    [job] = engine.acquire("cv-extract-new", "w1", 1)
    with pytest.raises(EngineError):
        engine.complete(job.job.id, "w2", {})
    assert engine.acquire("cv-extract-new", "w2", 1) == []
    clock.advance(timedelta(seconds=SETTINGS.lock_duration_s))
    [again] = engine.acquire("cv-extract-new", "w2", 1)
    engine.complete(again.job.id, "w2", {})


def test_timer_starts_assignment_after_cycle(tmp_path: Path) -> None:
    """Timer start chỉ kích hoạt khi tới chu kỳ, mỗi lần một instance."""
    engine, clock = _engine(tmp_path)
    assert engine.fire_timers() == []
    clock.advance(timedelta(hours=24))
    assert len(engine.fire_timers()) == 1
    assert engine.fire_timers() == []
    assert len(engine.acquire("mn-assign", "w", 5)) == 1


def test_runner_respects_priority_and_slots(tmp_path: Path) -> None:
    """Hàng CV mới chiếm slot trước; backfill chỉ chạy khi còn slot."""
    engine, clock = _engine(tmp_path)
    for i in range(3):
        _ingest(engine, f"new-{i}")
        _ingest(engine, f"old-{i}", "cv-extract-backfill")
    order: list[str] = []

    def record(locked: LockedJob) -> dict[str, object]:
        order.append(str(locked.variables["docId"]))
        return {}

    topics = TopicSettings(
        ("cv-extract-new", "cv-extract-lazy", "cv-extract-backfill"), 2, ("cv-match-n1",)
    )
    handlers: dict[str, Handler] = dict.fromkeys((*topics.extract_priority, "cv-match-n1"), record)
    runner = Runner(engine, handlers, topics, retry_s=30)
    runner.step()
    assert order[:2] == ["new-0", "new-1"]
    runner.run_until_idle(clock)
    assert order.index("new-2") < order.index("old-0")
    done = engine.conn.execute(
        "SELECT COUNT(*) FROM process_instances WHERE status = 'completed'"
    ).fetchone()[0]
    assert done == 6

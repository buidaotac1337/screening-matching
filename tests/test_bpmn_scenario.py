"""Kiểm tra end-to-end BPMN simulator trên dữ liệu nhỏ: kịch bản M5 và REST External Worker."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from screening_matching.api.app import create_app
from screening_matching.bpmn_sim.cli import build_runtime, replay_backend
from screening_matching.bpmn_sim.clock import ManualClock
from screening_matching.bpmn_sim.config import load_scheduler_config
from screening_matching.bpmn_sim.definitions import load_processes
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.handlers import FlakyBackend
from screening_matching.bpmn_sim.scenario import pick_plan, run_scenario
from screening_matching.config.paths import find_repo_root
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.matching.env import load_env
from screening_matching.storage.connection import connect
from tests.gen_helpers import fonts_available, run_generation

pytestmark = pytest.mark.skipif(not fonts_available(), reason="cần font Arial để render CV lớp T")


@dataclass(frozen=True, slots=True)
class Dataset:
    """DB nhỏ đã nạp oracle và chỉ mục."""

    root: Path
    db: Path


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Dataset:
    """60 CV lớp S, 6 CV lớp T chưa trích xuất."""
    root = tmp_path_factory.mktemp("bpmn")
    conn, _, _ = run_generation(root, GenerationPlan(60, 6, 1, 66))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    load_env(repo).indexer().rebuild(conn)
    conn.close()
    return Dataset(root, root / "mock.sqlite")


def test_end_to_end_scenario(dataset: Dataset) -> None:
    """Ba process chạy hết; lỗi tạm thời qua dead-letter rồi chạy lại; lỗi nghiệp vụ tới task."""
    conn = connect(dataset.db)
    clock = ManualClock(datetime(2026, 12, 1, 8, tzinfo=UTC))
    plan = pick_plan(conn, seed=7, count=4)
    backend = FlakyBackend(
        replay_backend(find_repo_root().configs), permanent=frozenset({plan.broken_cv})
    )
    runtime = build_runtime(conn, dataset.root / "state.sqlite", clock, backend)
    backend.transient[plan.flaky_cv] = runtime.scheduler.engine.default_retries
    report = run_scenario(runtime.engine, runtime.runner, clock, plan)
    events = {row[0] for row in runtime.engine.conn.execute("SELECT DISTINCT kind FROM events")}
    final = report.steps["manual_review"].counts
    decisions = conn.execute(
        "SELECT decision, COUNT(*) FROM review_decisions GROUP BY 1"
    ).fetchall()
    assignments = conn.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]
    flaky_ir = conn.execute(
        "SELECT 1 FROM ir_scoring WHERE doc_id = ?", (plan.flaky_cv,)
    ).fetchone()
    runtime.engine.close()
    conn.close()
    assert report.steps["timer_assignment"].counts["jobs"].get("dead") == 1
    assert {"job_dead", "bpmn_error", "job_requeued", "task_completed"} <= events
    assert final == {
        "instances": {"completed": final["instances"]["completed"]},
        "jobs": final["jobs"],
        "tasks": {"completed": final["tasks"]["completed"]},
    }
    assert "dead" not in final["jobs"]
    assert flaky_ir is not None
    assert {row[0] for row in decisions} <= {"approve", "override"}
    assert assignments > 0


@pytest.fixture
def client(dataset: Dataset, tmp_path: Path) -> Iterator[TestClient]:
    """API có engine với đồng hồ tay."""
    settings = load_scheduler_config(find_repo_root().configs).engine
    clock = ManualClock(datetime(2026, 12, 1, 8, tzinfo=UTC))
    engine = Engine(tmp_path / "state.sqlite", load_processes(), clock, settings)
    with TestClient(create_app(dataset.db, engine)) as test_client:
        yield test_client
    engine.close()


def test_external_worker_rest_contract(client: TestClient) -> None:
    """Worker qua REST: khởi tạo, acquire, complete sai worker bị 409, fail về 0 vào dead-letter."""
    started = client.post(
        "/runtime/process-instances",
        json={
            "processDefinitionKey": "cv_ingestion",
            "businessKey": "cv-x",
            "variables": [
                {"name": "docId", "type": "string", "value": "cv-x"},
                {"name": "extractTopic", "type": "string", "value": "cv-extract-new"},
            ],
        },
    )
    assert started.status_code == 201
    jobs = client.post(
        "/external-job-api/acquire/jobs",
        json={
            "topic": "cv-extract-new",
            "workerId": "w1",
            "numberOfTasks": 5,
            "lockDuration": "PT1M",
        },
    ).json()
    assert [job["elementId"] for job in jobs] == ["extract"]
    job_id = jobs[0]["id"]
    wrong = client.post(
        f"/external-job-api/acquire/jobs/{job_id}/complete", json={"workerId": "w2"}
    )
    assert wrong.status_code == 409
    failed = client.post(
        f"/external-job-api/acquire/jobs/{job_id}/fail",
        json={"workerId": "w1", "errorMessage": "timeout", "retries": 0},
    )
    assert failed.status_code == 204
    stats = client.get("/processes/cv_ingestion/stats").json()
    assert stats["nodes"]["extract"] == {"dead": 1}
    assert stats["instances"] == {"incident": 1}
    assert client.post(f"/ops/dead-letter/{job_id}/retry").status_code == 204
    assert client.get("/processes/cv_ingestion/xml").text.startswith("<?xml")


def test_task_override_requires_reason(client: TestClient) -> None:
    """Hộp việc: ghi đè thiếu lý do bị từ chối; có lý do thì task hoàn thành."""
    client.post(
        "/runtime/process-instances",
        json={
            "processDefinitionKey": "jd_screening",
            "businessKey": "jd-0001",
            "variables": [{"name": "jdId", "type": "string", "value": "jd-0001"}],
        },
    )
    [job] = client.post(
        "/external-job-api/acquire/jobs", json={"topic": "jd-funnel", "workerId": "w"}
    ).json()
    client.post(f"/external-job-api/acquire/jobs/{job['id']}/complete", json={"workerId": "w"})
    [task] = client.get("/tasks").json()
    item = {"item_id": "jd-0001:cv-s-0000001", "decision": "override"}
    assert (
        client.post(f"/tasks/{task['id']}/complete", json={"decisions": [item]}).status_code == 422
    )
    item["reason"] = "Cần phỏng vấn thêm"
    done = client.post(f"/tasks/{task['id']}/complete", json={"decisions": [item]})
    assert done.status_code == 204
    assert client.get("/tasks").json() == []

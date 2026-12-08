"""Sơ đồ BPMN, bộ đếm theo node, hộp việc recruiter và thao tác dead-letter (SPEC §4G, §4L)."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator

from screening_matching.api.state import engine_of, state_of
from screening_matching.bpmn_sim.flow import EngineError
from screening_matching.bpmn_sim.recruiter_mock import Decision, record_decisions
from screening_matching.bpmn_sim.task_store import get_task

router = APIRouter()


@router.get("/processes")
def processes(request: Request) -> list[dict[str, object]]:
    """Danh sách process và nút.

    Args:
        request: Request.

    Returns:
        Process kèm nút.
    """
    return [
        {
            "key": definition.key,
            "name": definition.name,
            "nodes": [
                {"id": n.id, "kind": n.kind, "name": n.name, "topic": n.topic}
                for n in definition.nodes.values()
            ],
        }
        for definition in engine_of(request).processes.values()
    ]


@router.get("/processes/{key}/xml")
def process_xml(request: Request, key: str) -> Response:
    """XML gốc để bpmn-js vẽ.

    Args:
        request: Request.
        key: Key process.

    Returns:
        ``application/xml``.

    Raises:
        HTTPException: 404 nếu không có process.
    """
    definition = engine_of(request).processes.get(key)
    if definition is None:
        raise HTTPException(status_code=404, detail=f"không có process {key}")
    return Response(definition.xml, media_type="application/xml")


@router.get("/processes/{key}/stats")
def process_stats(request: Request, key: str) -> dict[str, object]:
    """Bộ đếm theo nút: instance đang đứng, job theo trạng thái, task mở.

    Args:
        request: Request.
        key: Key process.

    Returns:
        Bộ đếm theo nút và theo trạng thái instance.
    """
    engine = engine_of(request)
    with engine.lock:
        conn = engine.conn
        jobs = conn.execute(
            "SELECT j.node_id, j.status, COUNT(*) FROM jobs j JOIN process_instances p"
            " ON p.id = j.instance_id WHERE p.process_key = ? GROUP BY j.node_id, j.status",
            (key,),
        ).fetchall()
        tasks = conn.execute(
            "SELECT t.node_id, COUNT(*) FROM user_tasks t JOIN process_instances p"
            " ON p.id = t.instance_id WHERE p.process_key = ? AND t.status = 'open'"
            " GROUP BY t.node_id",
            (key,),
        ).fetchall()
        statuses = conn.execute(
            "SELECT status, COUNT(*) FROM process_instances WHERE process_key = ? GROUP BY status",
            (key,),
        ).fetchall()
    nodes: dict[str, dict[str, int]] = {}
    for node_id, status, count in jobs:
        nodes.setdefault(node_id, {})[status] = count
    for node_id, count in tasks:
        nodes.setdefault(node_id, {})["open_tasks"] = count
    return {"key": key, "instances": {row[0]: row[1] for row in statuses}, "nodes": nodes}


@router.get("/processes/{key}/nodes/{node_id}/instances")
def node_instances(request: Request, key: str, node_id: str) -> list[dict[str, object]]:
    """Instance đang đứng tại một nút (màn Luồng: bấm nút để xem).

    Args:
        request: Request.
        key: Key process.
        node_id: Nút.

    Returns:
        Instance kèm biến tham chiếu và job gần nhất.
    """
    engine = engine_of(request)
    with engine.lock:
        rows = engine.conn.execute(
            "SELECT p.id, p.business_key, p.status, p.variables_json, j.id, j.status, j.retries,"
            " j.error_message FROM process_instances p LEFT JOIN jobs j ON j.instance_id = p.id"
            " AND j.node_id = p.current_node AND j.status <> 'done'"
            " WHERE p.process_key = ? AND p.current_node = ? AND p.status <> 'completed'"
            " ORDER BY p.started_at LIMIT 200",
            (key, node_id),
        ).fetchall()
    return [
        {
            "id": row[0],
            "business_key": row[1],
            "status": row[2],
            "variables": json.loads(row[3]),
            "job": None
            if row[4] is None
            else {"id": row[4], "status": row[5], "retries": row[6], "error": row[7]},
        }
        for row in rows
    ]


@router.get("/tasks")
def tasks(
    request: Request, status: Literal["open", "completed"] = "open"
) -> list[dict[str, object]]:
    """Hộp việc: user task theo trạng thái.

    Args:
        request: Request.
        status: Trạng thái.

    Returns:
        Task kèm biến tham chiếu của instance.
    """
    engine = engine_of(request)
    with engine.lock:
        rows = engine.conn.execute(
            "SELECT t.id, t.node_id, t.name, t.created_at, t.outcome_json, p.process_key,"
            " p.variables_json FROM user_tasks t JOIN process_instances p ON p.id = t.instance_id"
            " WHERE t.status = ? ORDER BY t.created_at DESC, t.id LIMIT 200",
            (status,),
        ).fetchall()
    return [
        {
            "id": row[0],
            "node_id": row[1],
            "name": row[2],
            "created_at": row[3],
            "outcome": None if row[4] is None else json.loads(row[4]),
            "process_key": row[5],
            "variables": json.loads(row[6]),
        }
        for row in rows
    ]


class ItemDecision(BaseModel):
    """Quyết định cho một mục; ghi đè bắt buộc có lý do.

    Attributes:
        item_id: Mã mục (``jd:cv`` hoặc ``batch:cv:jd``).
        decision: ``approve``, ``override`` hoặc ``defer``.
        reason: Lý do.
    """

    item_id: str
    decision: Literal["approve", "override", "defer"]
    reason: str | None = None

    @model_validator(mode="after")
    def _reason_required(self) -> ItemDecision:
        """Ghi đè phải có lý do (không có auto-reject)."""
        if self.decision == "override" and not (self.reason or "").strip():
            msg = "ghi đè bắt buộc có lý do"
            raise ValueError(msg)
        return self


class CompleteTask(BaseModel):
    """Thân hoàn thành task.

    Attributes:
        decisions: Quyết định từng mục (có thể rỗng với task xử lý thủ công).
        resolution: Kết quả xử lý thủ công.
    """

    decisions: list[ItemDecision] = Field(default_factory=list)
    resolution: str | None = None


@router.post("/tasks/{task_id}/complete", status_code=204)
def complete_task(
    request: Request,
    task_id: str,
    body: CompleteTask,
    x_actor: Annotated[str, Header()] = "recruiter-demo",
) -> None:
    """Hoàn thành user task: ghi quyết định vào ``review_decisions`` rồi cho process đi tiếp.

    Args:
        request: Request.
        task_id: Mã task.
        body: Quyết định.
        x_actor: Người duyệt.

    Raises:
        HTTPException: 404 nếu không có task, 409 nếu task đã xong.
    """
    engine = engine_of(request)
    try:
        with engine.lock:
            task = get_task(engine.conn, task_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"không có task {task_id}") from error
    if task.status != "open":
        raise HTTPException(status_code=409, detail=f"task {task_id} đã hoàn thành")
    decisions = [Decision(d.item_id, d.decision, d.reason) for d in body.decisions]
    with state_of(request).db.writer() as conn:
        record_decisions(conn, x_actor, decisions, engine.clock.now().isoformat())
    overrides = sum(1 for d in decisions if d.decision == "override")
    outcome: dict[str, object] = {"reviewer": x_actor, "approved": len(decisions) - overrides}
    outcome["overrides"] = overrides
    if body.resolution:
        outcome["resolution"] = body.resolution
    try:
        engine.complete_task(task_id, outcome)
    except EngineError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/ops/dead-letter/{job_id}/retry", status_code=204)
def retry_dead_letter(request: Request, job_id: str) -> None:
    """Đưa job dead-letter về hàng đợi.

    Args:
        request: Request.
        job_id: Mã job.

    Raises:
        HTTPException: 404/409.
    """
    try:
        engine_of(request).retry_dead(job_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"không có job {job_id}") from error
    except EngineError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error

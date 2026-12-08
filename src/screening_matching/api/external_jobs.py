"""REST theo hình dạng External Worker API của Flowable (SPEC §4H).

[KIỂM TRA] đường dẫn và tên trường với tài liệu Flowable trước khi tích hợp thật. Biến đi theo
dạng ``[{name, type, value}]`` như Flowable REST. Lỗi trạng thái (job không bị khóa bởi worker
này) trả 409; không có job/task trả 404.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from screening_matching.api.state import engine_of
from screening_matching.bpmn_sim.definitions import DefinitionError, parse_duration
from screening_matching.bpmn_sim.engine import LockedJob
from screening_matching.bpmn_sim.flow import EngineError
from screening_matching.bpmn_sim.worker import from_rest_variables, to_rest_variables

router = APIRouter()
PREFIX: Final = "/external-job-api/acquire/jobs"


class FlowableBody(BaseModel):
    """Thân request dùng tên trường camelCase của Flowable REST."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AcquireRequest(FlowableBody):
    """Thân ``acquire``.

    Attributes:
        topic: Topic.
        worker_id: Mã worker.
        number_of_tasks: Số job tối đa.
        lock_duration: Thời hạn khóa ISO 8601 (ví dụ ``PT5M``).
    """

    topic: str
    worker_id: str
    number_of_tasks: int = Field(1, ge=1, le=100)
    lock_duration: str | None = None


class CompleteRequest(FlowableBody):
    """Thân ``complete`` và ``bpmnError``.

    Attributes:
        worker_id: Mã worker.
        variables: Biến ``[{name, type, value}]``.
        error_code: Mã lỗi BPMN (chỉ với ``bpmnError``).
    """

    worker_id: str
    variables: list[dict[str, object]] = Field(default_factory=list)
    error_code: str | None = None


class FailRequest(FlowableBody):
    """Thân ``fail``.

    Attributes:
        worker_id: Mã worker.
        error_message: Lỗi.
        retries: Số lần thử còn lại.
        retry_timeout: Chờ trước lần thử lại (ISO 8601).
    """

    worker_id: str
    error_message: str
    retries: int = Field(ge=0)
    retry_timeout: str = "PT30S"


class StartRequest(FlowableBody):
    """Thân khởi tạo process.

    Attributes:
        process_definition_key: Key process.
        business_key: Khóa nghiệp vụ.
        variables: Biến ban đầu.
    """

    process_definition_key: str
    business_key: str | None = None
    variables: list[dict[str, object]] = Field(default_factory=list)


@router.post(PREFIX)
def acquire(request: Request, body: AcquireRequest) -> list[dict[str, object]]:
    """Khóa job theo topic.

    Args:
        request: Request.
        body: Tham số.

    Returns:
        Job đã khóa kèm biến process.
    """
    lock_s = None if body.lock_duration is None else _seconds(body.lock_duration)
    jobs = engine_of(request).acquire(body.topic, body.worker_id, body.number_of_tasks, lock_s)
    return [_job_json(item) for item in jobs]


@router.post(PREFIX + "/{job_id}/complete", status_code=204)
def complete(request: Request, job_id: str, body: CompleteRequest) -> None:
    """Báo xong.

    Args:
        request: Request.
        job_id: Mã job.
        body: Biến đầu ra.
    """
    engine = engine_of(request)
    _guard(
        lambda: engine.complete(job_id, body.worker_id, from_rest_variables(list(body.variables)))
    )


@router.post(PREFIX + "/{job_id}/fail", status_code=204)
def fail(request: Request, job_id: str, body: FailRequest) -> None:
    """Báo lỗi tạm thời; ``retries == 0`` đưa job vào dead-letter.

    Args:
        request: Request.
        job_id: Mã job.
        body: Lỗi và số lần thử còn lại.
    """
    engine = engine_of(request)
    retry_s = _seconds(body.retry_timeout)
    _guard(lambda: engine.fail(job_id, body.worker_id, body.error_message, body.retries, retry_s))


@router.post(PREFIX + "/{job_id}/bpmnError", status_code=204)
def bpmn_error(request: Request, job_id: str, body: CompleteRequest) -> None:
    """Báo lỗi nghiệp vụ.

    Args:
        request: Request.
        job_id: Mã job.
        body: Mã lỗi và biến.

    Raises:
        HTTPException: 422 nếu thiếu ``errorCode``.
    """
    if not body.error_code:
        raise HTTPException(status_code=422, detail="thiếu errorCode")
    engine, code = engine_of(request), body.error_code
    variables = from_rest_variables(list(body.variables))
    _guard(lambda: engine.bpmn_error(job_id, body.worker_id, code, variables))


@router.post("/runtime/process-instances", status_code=201)
def start_process(request: Request, body: StartRequest) -> dict[str, object]:
    """Khởi tạo process theo key (message/none start).

    Args:
        request: Request.
        body: Key, khóa nghiệp vụ, biến.

    Returns:
        Mã instance.
    """
    engine = engine_of(request)
    variables = from_rest_variables(list(body.variables))
    instance: list[str] = []
    _guard(
        lambda: instance.append(
            engine.start(body.process_definition_key, variables, body.business_key)
        )
    )
    return {"id": instance[0], "processDefinitionKey": body.process_definition_key}


def _guard(action: Callable[[], object]) -> None:
    """Đổi lỗi engine sang mã HTTP."""
    try:
        action()
    except KeyError as error:
        raise HTTPException(status_code=404, detail=f"không có {error.args[0]}") from error
    except EngineError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


def _seconds(duration: str) -> int:
    """Số giây của duration ISO 8601, 422 nếu sai dạng."""
    try:
        return int(parse_duration(duration).total_seconds())
    except DefinitionError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _job_json(locked: LockedJob) -> dict[str, object]:
    """Job dạng JSON của Flowable REST."""
    job = locked.job
    return {
        "id": job.id,
        "processInstanceId": job.instance_id,
        "processDefinitionKey": locked.process_key,
        "elementId": job.node_id,
        "topic": job.topic,
        "retries": job.retries,
        "lockOwner": job.lock_owner,
        "businessKey": locked.business_key,
        "variables": to_rest_variables(locked.variables),
    }

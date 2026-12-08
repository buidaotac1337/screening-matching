"""Hợp đồng External Worker: cổng tới engine (trong tiến trình hoặc HTTP) và vòng xử lý một job.

Handler trả biến đầu ra, hoặc ném ``TransientError`` (thử lại, rồi vào dead-letter) hoặc
``BusinessError`` (lỗi nghiệp vụ, đi theo boundary error của BPMN).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Final, Protocol

import httpx

from screening_matching.bpmn_sim.engine import LockedJob
from screening_matching.bpmn_sim.store import Job
from screening_matching.typed_mapping import as_mapping, get_list, get_str

LOGGER = logging.getLogger(__name__)
API_PREFIX: Final = "/external-job-api"


class TransientError(RuntimeError):
    """Lỗi tạm thời (model không phản hồi, timeout): job được thử lại."""


class BusinessError(RuntimeError):
    """Lỗi nghiệp vụ có mã BPMN (ví dụ tài liệu không đọc được).

    Args:
        code: Mã lỗi khớp ``errorCode`` trong BPMN.
        message: Mô tả (không chứa nội dung CV).
    """

    def __init__(self, code: str, message: str) -> None:
        """Ghi mã lỗi."""
        super().__init__(message)
        self.code = code


Handler = Callable[[LockedJob], dict[str, object]]


class JobPort(Protocol):
    """Các thao tác worker cần từ engine (Engine thỏa trực tiếp; ``HttpJobPort`` qua REST)."""

    def acquire(self, topic: str, worker_id: str, count: int) -> list[LockedJob]:
        """Khóa job theo topic."""
        ...

    def complete(self, job_id: str, worker_id: str, variables: dict[str, object]) -> None:
        """Báo xong."""
        ...

    def fail(self, job_id: str, worker_id: str, message: str, retries: int, retry_s: int) -> None:
        """Báo lỗi tạm thời."""
        ...

    def bpmn_error(
        self, job_id: str, worker_id: str, code: str, variables: dict[str, object]
    ) -> None:
        """Báo lỗi nghiệp vụ."""
        ...

    def start(
        self, process_key: str, variables: dict[str, object], business_key: str | None = None
    ) -> str:
        """Khởi tạo process (message start)."""
        ...


def run_job(
    port: JobPort, worker_id: str, locked: LockedJob, handler: Handler, retry_s: int
) -> str:
    """Chạy handler cho một job đã khóa và báo kết quả về engine.

    Args:
        port: Cổng tới engine.
        worker_id: Mã worker.
        locked: Job đã khóa.
        handler: Handler của topic.
        retry_s: Chờ trước lần thử lại.

    Returns:
        ``completed``, ``failed`` hoặc ``bpmn_error``.
    """
    job = locked.job
    try:
        variables = handler(locked)
    except TransientError as error:
        port.fail(job.id, worker_id, str(error), job.retries - 1, retry_s)
        LOGGER.info("job %s lỗi tạm thời, còn %d lần", job.id, job.retries - 1)
        return "failed"
    except BusinessError as error:
        port.bpmn_error(job.id, worker_id, error.code, {"errorCode": error.code})
        LOGGER.info("job %s lỗi nghiệp vụ %s", job.id, error.code)
        return "bpmn_error"
    port.complete(job.id, worker_id, variables)
    return "completed"


class HttpJobPort:
    """Cổng REST theo hình dạng External Worker API của Flowable, timeout tường minh.

    Args:
        base_url: Địa chỉ engine (simulator hoặc Flowable).
        timeout_s: Timeout mỗi lệnh gọi.
    """

    def __init__(self, base_url: str, timeout_s: float) -> None:
        """Tạo client HTTP."""
        self.client = httpx.Client(base_url=base_url, timeout=timeout_s)

    def acquire(self, topic: str, worker_id: str, count: int) -> list[LockedJob]:
        """``POST /external-job-api/acquire/jobs``.

        Args:
            topic: Topic.
            worker_id: Mã worker.
            count: Số job tối đa.

        Returns:
            Job đã khóa.
        """
        body = {"topic": topic, "workerId": worker_id, "numberOfTasks": count}
        response = self.client.post(f"{API_PREFIX}/acquire/jobs", json=body)
        response.raise_for_status()
        return [_locked(item) for item in response.json()]

    def complete(self, job_id: str, worker_id: str, variables: dict[str, object]) -> None:
        """``POST .../acquire/jobs/{id}/complete``.

        Args:
            job_id: Mã job.
            worker_id: Mã worker.
            variables: Biến đầu ra.
        """
        body: dict[str, object] = {"workerId": worker_id, "variables": to_rest_variables(variables)}
        self._post(f"{job_id}/complete", body)

    def fail(self, job_id: str, worker_id: str, message: str, retries: int, retry_s: int) -> None:
        """``POST .../acquire/jobs/{id}/fail``.

        Args:
            job_id: Mã job.
            worker_id: Mã worker.
            message: Lỗi.
            retries: Số lần thử còn lại.
            retry_s: Chờ trước lần thử lại.
        """
        body = {
            "workerId": worker_id,
            "errorMessage": message,
            "retries": retries,
            "retryTimeout": f"PT{retry_s}S",
        }
        self._post(f"{job_id}/fail", body)

    def bpmn_error(
        self, job_id: str, worker_id: str, code: str, variables: dict[str, object]
    ) -> None:
        """``POST .../acquire/jobs/{id}/bpmnError``.

        Args:
            job_id: Mã job.
            worker_id: Mã worker.
            code: Mã lỗi.
            variables: Biến kèm theo.
        """
        body: dict[str, object] = {
            "workerId": worker_id,
            "errorCode": code,
            "variables": to_rest_variables(variables),
        }
        self._post(f"{job_id}/bpmnError", body)

    def start(
        self, process_key: str, variables: dict[str, object], business_key: str | None = None
    ) -> str:
        """``POST /runtime/process-instances`` (khởi tạo theo key).

        Args:
            process_key: Key process.
            variables: Biến ban đầu.
            business_key: Khóa nghiệp vụ.

        Returns:
            Mã instance.
        """
        body = {
            "processDefinitionKey": process_key,
            "businessKey": business_key,
            "variables": to_rest_variables(variables),
        }
        response = self.client.post("/runtime/process-instances", json=body)
        response.raise_for_status()
        return get_str(as_mapping(response.json(), "instance"), "id")

    def _post(self, path: str, body: dict[str, object]) -> None:
        """Gửi lệnh tới một job."""
        response = self.client.post(f"{API_PREFIX}/acquire/jobs/{path}", json=body)
        response.raise_for_status()


def to_rest_variables(variables: dict[str, object]) -> list[dict[str, object]]:
    """Biến dạng danh sách ``{name, type, value}`` của Flowable REST.

    Args:
        variables: Biến.

    Returns:
        Danh sách biến.
    """
    kinds = {bool: "boolean", int: "integer", float: "double", str: "string"}
    return [
        {"name": name, "type": kinds.get(type(value), "json"), "value": value}
        for name, value in variables.items()
    ]


def from_rest_variables(items: list[object]) -> dict[str, object]:
    """Ngược của ``to_rest_variables``.

    Args:
        items: Danh sách biến.

    Returns:
        Biến.
    """
    out: dict[str, object] = {}
    for item in items:
        entry = as_mapping(item, "variable")
        out[get_str(entry, "name")] = entry.get("value")
    return out


def _locked(item: object) -> LockedJob:
    """Job đã khóa từ JSON của REST."""
    data = as_mapping(item, "job")
    variables = from_rest_variables(get_list(data, "variables"))
    job = Job(
        id=get_str(data, "id"),
        instance_id=get_str(data, "processInstanceId"),
        node_id=get_str(data, "elementId"),
        topic=get_str(data, "topic"),
        status="locked",
        retries=int(str(data.get("retries", 0))),
        lock_owner=str(data.get("lockOwner")),
        error_message=None,
    )
    business = data.get("businessKey")
    return LockedJob(
        job,
        get_str(data, "processDefinitionKey"),
        None if business is None else str(business),
        variables,
    )

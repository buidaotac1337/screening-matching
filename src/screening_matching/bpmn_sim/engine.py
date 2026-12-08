"""Engine BPMN tối giản: chạy token qua start → external/user task → end, retry, dead-letter.

Ngữ nghĩa theo Flowable External Worker (SPEC §4H): worker ``acquire`` job theo topic kèm thời hạn
khóa, rồi ``complete``, ``fail`` (giảm retries; về 0 thì vào dead-letter) hoặc ``bpmn_error``
(đi theo boundary error nếu có). Mọi thao tác ghi chạy dưới một khóa: một writer duy nhất (B6).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from screening_matching.bpmn_sim import store, task_store
from screening_matching.bpmn_sim.clock import Clock
from screening_matching.bpmn_sim.config import EngineSettings
from screening_matching.bpmn_sim.definitions import ProcessDef
from screening_matching.bpmn_sim.flow import EngineError, Flow
from screening_matching.bpmn_sim.store import Job
from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import migrate

STATE_PACKAGE: Final = "screening_matching.bpmn_sim"


@dataclass(frozen=True, slots=True)
class LockedJob:
    """Job đã khóa cho một worker, kèm ngữ cảnh worker cần.

    Attributes:
        job: Job.
        process_key: Key process.
        business_key: Khóa nghiệp vụ.
        variables: Biến process (chỉ tham chiếu).
    """

    job: Job
    process_key: str
    business_key: str | None
    variables: dict[str, object]


class Engine:
    """Engine trạng thái trong SQLite.

    Args:
        state_db: File ``bpmn_state.sqlite``.
        processes: Định nghĩa process theo key.
        clock: Nguồn thời gian.
        settings: Khóa, retry.
    """

    def __init__(
        self,
        state_db: Path,
        processes: dict[str, ProcessDef],
        clock: Clock,
        settings: EngineSettings,
    ) -> None:
        """Mở (hoặc tạo) DB trạng thái và đặt lịch timer chưa có."""
        migrate(state_db, STATE_PACKAGE)
        self.conn = connect(state_db, shared=True)
        self.processes = processes
        self.clock = clock
        self.settings = settings
        self.lock = threading.RLock()
        self.flow = Flow(self.conn, processes, clock, settings.default_retries)
        with self.lock, self.conn:
            for definition in processes.values():
                if definition.timer_cycle is not None:
                    first = clock.now() + definition.timer_cycle
                    self.conn.execute(
                        "INSERT OR IGNORE INTO timers (process_key, next_fire_at) VALUES (?, ?)",
                        (definition.key, first.isoformat()),
                    )

    def close(self) -> None:
        """Đóng kết nối."""
        self.conn.close()

    def note(self, kind: str, **payload: object) -> None:
        """Ghi một sự kiện không gắn instance (ví dụ demo chấm lại) để UI nhận qua SSE.

        Args:
            kind: Loại sự kiện.
            **payload: Nội dung (chỉ số đo và tham chiếu).
        """
        with self.lock, self.conn:
            task_store.add_event(self.conn, self.clock.now(), kind, **payload)

    def start(
        self, process_key: str, variables: dict[str, object], business_key: str | None = None
    ) -> str:
        """Khởi tạo instance (message/none start); trùng khóa nghiệp vụ thì trả instance cũ.

        Args:
            process_key: Key process.
            variables: Biến ban đầu (chỉ tham chiếu).
            business_key: Khóa nghiệp vụ.

        Returns:
            Mã instance.

        Raises:
            EngineError: Nếu không có process.
        """
        if process_key not in self.processes:
            msg = f"không có process {process_key}"
            raise EngineError(msg)
        with self.lock, self.conn:
            return self.flow.start(process_key, variables, business_key)

    def acquire(
        self, topic: str, worker_id: str, count: int, lock_s: int | None = None
    ) -> list[LockedJob]:
        """Khóa tối đa ``count`` job của topic cho worker.

        Args:
            topic: Topic.
            worker_id: Mã worker.
            count: Số job tối đa.
            lock_s: Thời hạn khóa; mặc định theo cấu hình.

        Returns:
            Job đã khóa.
        """
        now = self.clock.now()
        until = now + timedelta(seconds=lock_s or self.settings.lock_duration_s)
        out: list[LockedJob] = []
        with self.lock, self.conn:
            for job_id in store.acquirable(self.conn, topic, now, count):
                store.set_job(
                    self.conn,
                    job_id,
                    now,
                    status="locked",
                    lock_owner=worker_id,
                    lock_expires_at=until.isoformat(),
                )
                job = store.get_job(self.conn, job_id)
                instance = store.get_instance(self.conn, job.instance_id)
                self.flow.event(
                    now, "job_locked", instance, job.node_id, job_id=job_id, worker=worker_id
                )
                out.append(
                    LockedJob(job, instance.process_key, instance.business_key, instance.variables)
                )
        return out

    def complete(self, job_id: str, worker_id: str, variables: dict[str, object]) -> None:
        """Worker báo xong: gộp biến đầu ra và đi tiếp.

        Args:
            job_id: Mã job.
            worker_id: Worker đang giữ khóa.
            variables: Biến đầu ra (chỉ tham chiếu).
        """
        now = self.clock.now()
        with self.lock, self.conn:
            job, instance = self.flow.held(job_id, worker_id)
            key = variables.get("idempotency_key")
            store.set_job(
                self.conn,
                job_id,
                now,
                status="done",
                lock_owner=None,
                idempotency_key=None if key is None else str(key),
            )
            instance = replace(instance, variables={**instance.variables, **variables})
            self.flow.event(now, "job_completed", instance, job.node_id, job_id=job_id)
            self.flow.leave(instance, job.node_id, now)

    def fail(self, job_id: str, worker_id: str, message: str, retries: int, retry_s: int) -> None:
        """Worker báo lỗi tạm thời. ``retries`` là số lần thử còn lại; về 0 thì vào dead-letter.

        Args:
            job_id: Mã job.
            worker_id: Worker đang giữ khóa.
            message: Lỗi (không chứa nội dung CV).
            retries: Số lần thử còn lại.
            retry_s: Chờ trước lần thử lại.
        """
        now = self.clock.now()
        with self.lock, self.conn:
            job, instance = self.flow.held(job_id, worker_id)
            if retries > 0:
                due = now + timedelta(seconds=retry_s)
                store.set_job(
                    self.conn,
                    job_id,
                    now,
                    status="pending",
                    retries=retries,
                    due_at=due.isoformat(),
                    lock_owner=None,
                    error_message=message,
                )
                self.flow.event(
                    now, "job_failed", instance, job.node_id, job_id=job_id, retries=retries
                )
                return
            store.set_job(
                self.conn,
                job_id,
                now,
                status="dead",
                retries=0,
                lock_owner=None,
                error_message=message,
            )
            instance = replace(instance, status="incident")
            store.save_instance(self.conn, instance, now)
            self.flow.event(now, "job_dead", instance, job.node_id, job_id=job_id, error=message)

    def bpmn_error(
        self, job_id: str, worker_id: str, code: str, variables: dict[str, object]
    ) -> None:
        """Worker ném lỗi nghiệp vụ: đi theo boundary error, không có thì thành incident.

        Args:
            job_id: Mã job.
            worker_id: Worker đang giữ khóa.
            code: Mã lỗi BPMN.
            variables: Biến kèm theo.
        """
        now = self.clock.now()
        with self.lock, self.conn:
            job, instance = self.flow.held(job_id, worker_id)
            definition = self.processes[instance.process_key]
            boundary = definition.boundaries.get(job.node_id)
            caught = boundary is not None and definition.nodes[boundary].error_code in {"", code}
            store.set_job(
                self.conn,
                job_id,
                now,
                status="error" if caught else "dead",
                lock_owner=None,
                error_message=code,
            )
            instance = replace(instance, variables={**instance.variables, **variables})
            self.flow.event(now, "bpmn_error", instance, job.node_id, job_id=job_id, code=code)
            if boundary is not None and caught:
                self.flow.leave(instance, boundary, now)
                return
            instance = replace(instance, status="incident")
            store.save_instance(self.conn, instance, now)

    def complete_task(self, task_id: str, variables: dict[str, object]) -> None:
        """Hoàn thành user task và đi tiếp.

        Args:
            task_id: Mã task.
            variables: Kết quả (quyết định, lý do).

        Raises:
            EngineError: Nếu task đã xong.
        """
        now = self.clock.now()
        with self.lock, self.conn:
            task = task_store.get_task(self.conn, task_id)
            if task.status != "open":
                msg = f"task {task_id} đã hoàn thành"
                raise EngineError(msg)
            task_store.close_task(self.conn, task_id, now, variables)
            instance = store.get_instance(self.conn, task.instance_id)
            instance = replace(instance, variables={**instance.variables, **variables})
            self.flow.event(now, "task_completed", instance, task.node_id, task_id=task_id)
            self.flow.leave(instance, task.node_id, now)

    def retry_dead(self, job_id: str, retries: int = 1) -> None:
        """Đưa job dead-letter về hàng đợi (thao tác vận hành).

        Args:
            job_id: Mã job.
            retries: Số lần thử cấp lại.

        Raises:
            EngineError: Nếu job không ở dead-letter.
        """
        now = self.clock.now()
        with self.lock, self.conn:
            job = store.get_job(self.conn, job_id)
            if job.status != "dead":
                msg = f"job {job_id} không ở dead-letter"
                raise EngineError(msg)
            store.set_job(
                self.conn, job_id, now, status="pending", retries=retries, due_at=now.isoformat()
            )
            instance = replace(store.get_instance(self.conn, job.instance_id), status="active")
            store.save_instance(self.conn, instance, now)
            self.flow.event(now, "job_requeued", instance, job.node_id, job_id=job_id)

    def fire_timers(self) -> list[str]:
        """Khởi tạo instance cho timer start đã đến hạn.

        Returns:
            Mã instance mới.
        """
        now = self.clock.now()
        started: list[str] = []
        with self.lock, self.conn:
            due = self.conn.execute(
                "SELECT process_key, next_fire_at FROM timers WHERE next_fire_at <= ?",
                (now.isoformat(),),
            ).fetchall()
            for process_key, fire_at in due:
                cycle = self.processes[process_key].timer_cycle or timedelta(days=1)
                started.append(self.flow.start(process_key, {"firedAt": fire_at}, fire_at))
                following = datetime.fromisoformat(fire_at) + cycle
                while following <= now:
                    following += cycle
                self.conn.execute(
                    "UPDATE timers SET next_fire_at = ? WHERE process_key = ?",
                    (following.isoformat(), process_key),
                )
        return started

    def next_due(self) -> datetime | None:
        """Thời điểm sớm nhất có việc mới (job chờ retry hoặc timer), cho mô phỏng rời rạc.

        Returns:
            Thời điểm, hoặc ``None`` nếu không còn gì hẹn giờ.
        """
        with self.lock:
            row = self.conn.execute(
                "SELECT MIN(t) FROM (SELECT MIN(due_at) AS t FROM jobs WHERE status = 'pending'"
                " UNION ALL SELECT MIN(next_fire_at) FROM timers)"
            ).fetchone()
        return None if row[0] is None else datetime.fromisoformat(row[0])

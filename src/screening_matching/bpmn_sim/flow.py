"""Di chuyển token qua các nút: tạo job, tạo user task, kết thúc instance, ghi sự kiện.

Được ``Engine`` gọi bên trong transaction và khóa ghi của nó.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime

from screening_matching.bpmn_sim import store, task_store
from screening_matching.bpmn_sim.clock import Clock
from screening_matching.bpmn_sim.definitions import ProcessDef
from screening_matching.bpmn_sim.store import Instance, Job
from screening_matching.bpmn_sim.task_store import UserTask


class EngineError(RuntimeError):
    """Thao tác không hợp lệ với trạng thái hiện tại hoặc định nghĩa process."""


class Flow:
    """Ngữ nghĩa chuyển nút.

    Args:
        conn: Kết nối DB trạng thái.
        processes: Định nghĩa process theo key.
        clock: Nguồn thời gian.
        default_retries: Số lần thử của job mới.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        processes: dict[str, ProcessDef],
        clock: Clock,
        default_retries: int,
    ) -> None:
        """Giữ tham chiếu tới tài nguyên dùng chung."""
        self.conn = conn
        self.processes = processes
        self.clock = clock
        self.default_retries = default_retries

    def start(
        self, process_key: str, variables: dict[str, object], business_key: str | None
    ) -> str:
        """Khởi tạo instance trong transaction đang mở."""
        if business_key is not None:
            existing = store.find_open_instance(self.conn, process_key, business_key)
            if existing is not None:
                return existing
        now = self.clock.now()
        definition = self.processes[process_key]
        instance_id = store.next_id(self.conn, "process_instances", process_key)
        instance = Instance(instance_id, process_key, business_key, "active", None, variables)
        store.insert_instance(self.conn, instance, now)
        self.event(now, "instance_started", instance, definition.start)
        self.leave(instance, definition.start, now)
        return instance_id

    def held(self, job_id: str, worker_id: str) -> tuple[Job, Instance]:
        """Job đang bị khóa bởi đúng worker này."""
        job = store.get_job(self.conn, job_id)
        if job.status != "locked" or job.lock_owner != worker_id:
            msg = f"job {job_id} không bị khóa bởi {worker_id} (trạng thái {job.status})"
            raise EngineError(msg)
        return job, store.get_instance(self.conn, job.instance_id)

    def leave(self, instance: Instance, node_id: str, now: datetime) -> None:
        """Rời một nút, vào nút kế tiếp theo sequence flow."""
        definition = self.processes[instance.process_key]
        target = definition.outgoing.get(node_id)
        if target is None:
            msg = f"{definition.key}.{node_id}: không có luồng ra"
            raise EngineError(msg)
        self._enter(instance, target, now)

    def _enter(self, instance: Instance, node_id: str, now: datetime) -> None:
        """Vào một nút: tạo job, tạo user task hoặc kết thúc instance."""
        definition = self.processes[instance.process_key]
        node = definition.nodes[node_id]
        instance = replace(instance, node=node_id)
        self.event(now, "node_entered", instance, node_id)
        if node.kind == "end":
            instance = replace(instance, status="completed")
            store.save_instance(self.conn, instance, now, ended=True)
            self.event(now, "instance_completed", instance, node_id)
            return
        store.save_instance(self.conn, instance, now)
        if node.kind == "external":
            job_id = store.next_id(self.conn, "jobs", "job")
            topic = definition.topic_for(node_id, instance.variables)
            retries = self.default_retries
            job = Job(job_id, instance.id, node_id, topic, "pending", retries, None, None)
            store.insert_job(self.conn, job, now)
            self.event(now, "job_created", instance, node_id, job_id=job_id, topic=topic)
        elif node.kind == "user":
            task_id = store.next_id(self.conn, "user_tasks", "task")
            task = UserTask(task_id, instance.id, node_id, node.name, "open", now.isoformat())
            task_store.insert_task(self.conn, task)
            self.event(now, "task_created", instance, node_id, task_id=task_id)
        else:
            msg = f"{definition.key}.{node_id}: không vào được nút loại {node.kind}"
            raise EngineError(msg)

    def event(
        self, now: datetime, kind: str, instance: Instance, node_id: str, **payload: object
    ) -> None:
        """Ghi sự kiện gắn với instance."""
        task_store.add_event(
            self.conn,
            now,
            kind,
            process_key=instance.process_key,
            instance_id=instance.id,
            node_id=node_id,
            **payload,
        )

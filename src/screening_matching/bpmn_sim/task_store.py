"""Truy cập SQL của ``bpmn_state.sqlite``: user task và nhật ký sự kiện."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class UserTask:
    """Một user task.

    Attributes:
        id: Mã task.
        instance_id: Instance sở hữu.
        node_id: Nút user task.
        name: Tên hiển thị.
        status: ``open`` hoặc ``completed``.
        created_at: Thời điểm tạo.
    """

    id: str
    instance_id: str
    node_id: str
    name: str
    status: str
    created_at: str


TASK_COLUMNS = "id, instance_id, node_id, name, status, created_at"


def insert_task(conn: sqlite3.Connection, task: UserTask) -> None:
    """Ghi user task mới.

    Args:
        conn: Kết nối.
        task: Task.
    """
    conn.execute(
        "INSERT INTO user_tasks (id, instance_id, node_id, name, status, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (task.id, task.instance_id, task.node_id, task.name, task.status, task.created_at),
    )


def get_task(conn: sqlite3.Connection, task_id: str) -> UserTask:
    """Đọc user task.

    Args:
        conn: Kết nối.
        task_id: Mã task.

    Returns:
        Task.

    Raises:
        KeyError: Nếu không có.
    """
    row = conn.execute(
        f"SELECT {TASK_COLUMNS} FROM user_tasks WHERE id = ?",  # noqa: S608 — danh sách cột là hằng số
        (task_id,),
    ).fetchone()
    if row is None:
        raise KeyError(task_id)
    return UserTask(*row)


def close_task(
    conn: sqlite3.Connection, task_id: str, now: datetime, outcome: dict[str, object]
) -> None:
    """Đánh dấu task đã hoàn thành kèm kết quả.

    Args:
        conn: Kết nối.
        task_id: Mã task.
        now: Thời điểm.
        outcome: Kết quả (quyết định, lý do).
    """
    conn.execute(
        "UPDATE user_tasks SET status = 'completed', completed_at = ?, outcome_json = ?"
        " WHERE id = ?",
        (now.isoformat(), json.dumps(outcome, ensure_ascii=False), task_id),
    )


def open_tasks(conn: sqlite3.Connection, node_id: str | None = None) -> list[UserTask]:
    """User task đang mở.

    Args:
        conn: Kết nối.
        node_id: Chỉ task của nút này.

    Returns:
        Task theo thứ tự tạo.
    """
    rows = conn.execute(
        f"SELECT {TASK_COLUMNS} FROM user_tasks WHERE status = 'open'"  # noqa: S608 — danh sách cột là hằng số
        " AND (? IS NULL OR node_id = ?) ORDER BY created_at, id",
        (node_id, node_id),
    ).fetchall()
    return [UserTask(*row) for row in rows]


def add_event(conn: sqlite3.Connection, now: datetime, kind: str, **refs: object) -> None:
    """Ghi một sự kiện (SSE và bộ đếm).

    Args:
        conn: Kết nối.
        now: Thời điểm.
        kind: Loại sự kiện.
        **refs: ``process_key``, ``instance_id``, ``node_id`` và phần còn lại vào payload.
    """
    process_key = refs.pop("process_key", None)
    instance_id = refs.pop("instance_id", None)
    node_id = refs.pop("node_id", None)
    conn.execute(
        "INSERT INTO events (ts, kind, process_key, instance_id, node_id, payload_json)"
        " VALUES (?,?,?,?,?,?)",
        (
            now.isoformat(),
            kind,
            process_key,
            instance_id,
            node_id,
            json.dumps(refs, ensure_ascii=False),
        ),
    )

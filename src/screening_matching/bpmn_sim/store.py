"""Truy cập SQL của ``bpmn_state.sqlite``: process instance và external job.

Mọi hàm nhận kết nối và chạy trong transaction do engine mở; không có logic BPMN ở đây.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from screening_matching.typed_mapping import as_mapping


@dataclass(frozen=True, slots=True)
class Instance:
    """Một process instance.

    Attributes:
        id: Mã instance.
        process_key: Key process.
        business_key: Khóa nghiệp vụ (``doc_id``, ``jd_id``...).
        status: ``active``, ``completed`` hoặc ``incident``.
        node: Nút hiện tại.
        variables: Biến process (chỉ tham chiếu).
    """

    id: str
    process_key: str
    business_key: str | None
    status: str
    node: str | None
    variables: dict[str, object]


@dataclass(frozen=True, slots=True)
class Job:
    """Một external worker job.

    Attributes:
        id: Mã job.
        instance_id: Instance sở hữu.
        node_id: Nút external task.
        topic: Topic đã giải biểu thức.
        status: ``pending``, ``locked``, ``done``, ``dead`` hoặc ``error``.
        retries: Số lần thử còn lại.
        lock_owner: Worker đang giữ khóa.
        error_message: Lỗi lần gần nhất.
    """

    id: str
    instance_id: str
    node_id: str
    topic: str
    status: str
    retries: int
    lock_owner: str | None
    error_message: str | None


JOB_COLUMNS = "id, instance_id, node_id, topic, status, retries, lock_owner, error_message"


def next_id(conn: sqlite3.Connection, table: str, prefix: str) -> str:
    """Mã tuần tự (tái lập được giữa các lần chạy cùng kịch bản).

    Args:
        conn: Kết nối.
        table: Một trong ``process_instances``, ``jobs``, ``user_tasks``.
        prefix: Tiền tố mã.

    Returns:
        Mã mới.
    """
    if table not in {"process_instances", "jobs", "user_tasks"}:
        msg = f"bảng không hợp lệ: {table}"
        raise ValueError(msg)
    count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # noqa: S608 — tên bảng thuộc danh sách cố định
    return f"{prefix}-{count + 1:07d}"


def insert_instance(conn: sqlite3.Connection, instance: Instance, now: datetime) -> None:
    """Ghi instance mới.

    Args:
        conn: Kết nối.
        instance: Instance.
        now: Thời điểm.
    """
    conn.execute(
        "INSERT INTO process_instances (id, process_key, business_key, status, current_node,"
        " variables_json, started_at) VALUES (?,?,?,?,?,?,?)",
        (
            instance.id,
            instance.process_key,
            instance.business_key,
            instance.status,
            instance.node,
            json.dumps(instance.variables, ensure_ascii=False),
            now.isoformat(),
        ),
    )


def find_open_instance(conn: sqlite3.Connection, process_key: str, business_key: str) -> str | None:
    """Instance chưa kết thúc có cùng khóa nghiệp vụ.

    Args:
        conn: Kết nối.
        process_key: Key process.
        business_key: Khóa nghiệp vụ.

    Returns:
        Mã instance hoặc ``None``.
    """
    row = conn.execute(
        "SELECT id FROM process_instances WHERE process_key = ? AND business_key = ?"
        " AND status <> 'completed'",
        (process_key, business_key),
    ).fetchone()
    return None if row is None else str(row[0])


def get_instance(conn: sqlite3.Connection, instance_id: str) -> Instance:
    """Đọc instance.

    Args:
        conn: Kết nối.
        instance_id: Mã instance.

    Returns:
        Instance.

    Raises:
        KeyError: Nếu không có.
    """
    row = conn.execute(
        "SELECT id, process_key, business_key, status, current_node, variables_json"
        " FROM process_instances WHERE id = ?",
        (instance_id,),
    ).fetchone()
    if row is None:
        raise KeyError(instance_id)
    variables = dict(as_mapping(json.loads(row[5]), "variables"))
    return Instance(row[0], row[1], row[2], row[3], row[4], variables)


def save_instance(
    conn: sqlite3.Connection, instance: Instance, now: datetime, *, ended: bool = False
) -> None:
    """Cập nhật trạng thái, nút hiện tại và biến của instance.

    Args:
        conn: Kết nối.
        instance: Trạng thái mới.
        now: Thời điểm.
        ended: Ghi thời điểm kết thúc.
    """
    conn.execute(
        "UPDATE process_instances SET status = ?, current_node = ?, variables_json = ?,"
        " ended_at = CASE WHEN ? THEN ? ELSE ended_at END WHERE id = ?",
        (
            instance.status,
            instance.node,
            json.dumps(instance.variables, ensure_ascii=False),
            int(ended),
            now.isoformat(),
            instance.id,
        ),
    )


def insert_job(conn: sqlite3.Connection, job: Job, now: datetime) -> None:
    """Ghi job mới, sẵn sàng lấy ngay.

    Args:
        conn: Kết nối.
        job: Job.
        now: Thời điểm.
    """
    stamp = now.isoformat()
    conn.execute(
        "INSERT INTO jobs (id, instance_id, node_id, topic, status, retries, due_at,"
        " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            job.id,
            job.instance_id,
            job.node_id,
            job.topic,
            job.status,
            job.retries,
            stamp,
            stamp,
            stamp,
        ),
    )


def acquirable(conn: sqlite3.Connection, topic: str, now: datetime, limit: int) -> list[str]:
    """Job lấy được: đang chờ và đến hạn, hoặc khóa đã quá hạn (worker chết).

    Args:
        conn: Kết nối.
        topic: Topic.
        now: Thời điểm.
        limit: Số job tối đa.

    Returns:
        Mã job theo thứ tự tạo.
    """
    stamp = now.isoformat()
    rows = conn.execute(
        "SELECT id FROM jobs WHERE topic = ? AND ((status = 'pending' AND due_at <= ?)"
        " OR (status = 'locked' AND lock_expires_at <= ?)) ORDER BY created_at, id LIMIT ?",
        (topic, stamp, stamp, limit),
    ).fetchall()
    return [str(row[0]) for row in rows]


def set_job(conn: sqlite3.Connection, job_id: str, now: datetime, **fields: object) -> None:
    """Cập nhật các cột của job.

    Args:
        conn: Kết nối.
        job_id: Mã job.
        now: Thời điểm (ghi vào ``updated_at``).
        **fields: Cột → giá trị; chỉ nhận cột trong danh sách cho phép.

    Raises:
        ValueError: Nếu có cột lạ.
    """
    allowed = {
        "status",
        "retries",
        "due_at",
        "lock_owner",
        "lock_expires_at",
        "error_message",
        "idempotency_key",
    }
    if not set(fields) <= allowed:
        msg = f"cột không cho phép: {set(fields) - allowed}"
        raise ValueError(msg)
    assignments = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f"UPDATE jobs SET {assignments}, updated_at = ? WHERE id = ?",  # noqa: S608 — tên cột đã kiểm theo danh sách
        (*fields.values(), now.isoformat(), job_id),
    )


def get_job(conn: sqlite3.Connection, job_id: str) -> Job:
    """Đọc job.

    Args:
        conn: Kết nối.
        job_id: Mã job.

    Returns:
        Job.

    Raises:
        KeyError: Nếu không có.
    """
    row = conn.execute(f"SELECT {JOB_COLUMNS} FROM jobs WHERE id = ?", (job_id,)).fetchone()  # noqa: S608 — danh sách cột là hằng số
    if row is None:
        raise KeyError(job_id)
    return Job(*row)

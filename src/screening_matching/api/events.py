"""SSE ``GET /events`` (SPEC §4G, §4L): đẩy sự kiện job, process, task và demo cho UI.

Server đọc bảng ``events`` của engine theo ``id`` tăng dần (mỗi 250 ms); client không phải
polling. Hỗ trợ ``Last-Event-ID`` để nối lại sau khi rớt kết nối.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, Final

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import StreamingResponse

from screening_matching.api.state import engine_of
from screening_matching.bpmn_sim.engine import Engine

router = APIRouter()
POLL_S: Final = 0.25
HEARTBEAT_S: Final = 15.0
BATCH: Final = 500


def read_events(engine: Engine, after: int) -> list[tuple[int, str, str]]:
    """Sự kiện mới hơn ``after``, đã định dạng SSE.

    Args:
        engine: Engine.
        after: Mã sự kiện cuối client đã nhận.

    Returns:
        (id, kind, data JSON).
    """
    with engine.lock:
        rows = engine.conn.execute(
            "SELECT id, ts, kind, process_key, instance_id, node_id, payload_json FROM events"
            " WHERE id > ? ORDER BY id LIMIT ?",
            (after, BATCH),
        ).fetchall()
    return [
        (
            row[0],
            row[2],
            json.dumps(
                {
                    "id": row[0],
                    "ts": row[1],
                    "kind": row[2],
                    "process_key": row[3],
                    "instance_id": row[4],
                    "node_id": row[5],
                    **json.loads(row[6]),
                },
                ensure_ascii=False,
            ),
        )
        for row in rows
    ]


def latest_event_id(engine: Engine) -> int:
    """Mã sự kiện lớn nhất hiện có.

    Args:
        engine: Engine.

    Returns:
        Mã, ``0`` nếu chưa có.
    """
    with engine.lock:
        row = engine.conn.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()
    return int(row[0])


@router.get("/events")
async def events(
    request: Request,
    after: Annotated[int | None, Query(ge=0)] = None,
    last_event_id: Annotated[int | None, Header()] = None,
) -> StreamingResponse:
    """Luồng SSE.

    Args:
        request: Request.
        after: Bắt đầu sau mã này; mặc định chỉ nhận sự kiện mới.
        last_event_id: Header trình duyệt gửi khi nối lại.

    Returns:
        Luồng ``text/event-stream``.
    """
    engine = engine_of(request)
    start = last_event_id if last_event_id is not None else after
    cursor = latest_event_id(engine) if start is None else start

    async def stream() -> AsyncIterator[str]:
        position, idle = cursor, 0.0
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            batch = await asyncio.to_thread(read_events, engine, position)
            for event_id, kind, data in batch:
                yield f"id: {event_id}\nevent: {kind}\ndata: {data}\n\n"
                position = event_id
            idle = 0.0 if batch else idle + POLL_S
            if idle >= HEARTBEAT_S:
                idle = 0.0
                yield ": heartbeat\n\n"
            if len(batch) < BATCH:
                await asyncio.sleep(POLL_S)

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)

"""Tạo ứng dụng FastAPI: router, orjson, header thời gian DB và tổng (SPEC §4G)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import ORJSONResponse
from fastapi.staticfiles import StaticFiles

from screening_matching.api import (
    assignments,
    browse,
    events,
    external_jobs,
    identity,
    ops,
    processes,
    search,
)
from screening_matching.api import demo as demo_api
from screening_matching.api.db import DbTimer
from screening_matching.api.state import load_state
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.demo.session import DemoSession

DB_HEADER = "X-DB-Time-Ms"
TOTAL_HEADER = "X-Total-Time-Ms"


def create_app(
    db_path: Path | None = None,
    engine: Engine | None = None,
    demo: DemoSession | None = None,
    ui_dist: Path | None = None,
) -> FastAPI:
    """Ứng dụng API (factory cho ``uvicorn --factory``).

    Args:
        db_path: File DB; mặc định theo biến môi trường ``SM_DB``.
        engine: Engine BPMN dựng sẵn (demo, test).
        demo: Phiên demo; bật ``/demo/*``.
        ui_dist: Bản build tĩnh của UI (``ui/dist``), phục vụ ở ``/``.

    Returns:
        Ứng dụng.
    """
    app = FastAPI(title="screening-matching", default_response_class=ORJSONResponse)
    app.state.api = load_state(db_path, engine)
    app.state.demo = demo

    @app.middleware("http")
    async def timing(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Đo tổng thời gian xử lý và thời gian DB, trả qua header."""
        started = time.perf_counter()
        request.state.db_timer = DbTimer()
        response = await call_next(request)
        response.headers[DB_HEADER] = f"{request.state.db_timer.total_ms:.3f}"
        total_ms = (time.perf_counter() - started) * 1000
        response.headers[TOTAL_HEADER] = f"{total_ms:.3f}"
        if request.url.path != "/events":
            request.app.state.api.latencies_ms.append(total_ms)
        return response

    app.include_router(search.router)
    app.include_router(identity.router)
    app.include_router(assignments.router)
    app.include_router(external_jobs.router)
    app.include_router(processes.router)
    app.include_router(browse.router)
    app.include_router(ops.router)
    app.include_router(events.router)
    app.include_router(demo_api.router)
    if ui_dist is not None and ui_dist.is_dir():
        # Gắn sau cùng: mọi đường dẫn API ở trên được khớp trước.
        app.mount("/", StaticFiles(directory=ui_dist, html=True), name="ui")
    return app

"""Trạng thái dùng chung của ứng dụng API, đọc từ biến môi trường khi khởi động."""

from __future__ import annotations

import json
import os
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from fastapi import HTTPException, Request

from screening_matching.api.db import Database, DbTimer
from screening_matching.bpmn_sim.clock import SystemClock
from screening_matching.bpmn_sim.config import load_scheduler_config
from screening_matching.bpmn_sim.definitions import load_processes
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.config.paths import RepoPaths, find_repo_root
from screening_matching.demo.scenario import load_demo_config
from screening_matching.matching.env import MatchEnv, load_env

DB_ENV: Final = "SM_DB"
GT_ENV: Final = "SM_DEMO_GROUND_TRUTH"
BPMN_ENV: Final = "SM_BPMN_STATE"
DEFAULT_DB: Final = "data/mock_db.sqlite"
LATENCY_WINDOW: Final = 2000


@dataclass(frozen=True, slots=True)
class ApiState:
    """Tài nguyên của một tiến trình API.

    Attributes:
        db: Kết nối DB.
        env: Tài nguyên matching (cấu hình, taxonomy).
        manifest: Manifest của lần chạy hiện hành (nếu đã sinh).
        show_ground_truth: Màn "Theo dấu một CV" được xem ground truth (chế độ demo).
        bpmn: Engine BPMN simulator, ``None`` nếu không bật.
        results: Thư mục ``benchmarks/results`` (màn Vận hành đọc kết quả bias mới nhất).
        rate_cv_per_min: R đo ở M2, để tính ETA backfill.
        latencies_ms: Tổng thời gian các request gần nhất (p95 API trên màn Vận hành).
    """

    db: Database
    env: MatchEnv
    manifest: dict[str, object]
    show_ground_truth: bool
    bpmn: Engine | None = None
    results: Path = Path("benchmarks/results")
    rate_cv_per_min: float = 0.0
    latencies_ms: deque[float] = field(default_factory=lambda: deque(maxlen=LATENCY_WINDOW))


def load_state(db_path: Path | None = None, engine: Engine | None = None) -> ApiState:
    """Dựng trạng thái từ repo và biến môi trường.

    Args:
        db_path: File DB; mặc định lấy ``SM_DB`` hoặc ``data/mock_db.sqlite``.
        engine: Engine BPMN dựng sẵn (demo); mặc định mở ``SM_BPMN_STATE`` nếu có.

    Returns:
        Trạng thái.
    """
    repo = find_repo_root()
    path = db_path or repo.root / os.environ.get(DB_ENV, DEFAULT_DB)
    manifest_file = repo.configs / "manifest.json"
    manifest = (
        json.loads(manifest_file.read_text(encoding="utf-8")) if manifest_file.is_file() else {}
    )
    return ApiState(
        db=Database(path),
        env=load_env(repo),
        manifest=manifest,
        show_ground_truth=os.environ.get(GT_ENV, "0") == "1",
        bpmn=engine or _engine_from_env(repo),
        results=repo.results,
        rate_cv_per_min=load_demo_config(repo.configs).replay_rate_cv_per_min,
    )


def _engine_from_env(repo: RepoPaths) -> Engine | None:
    """Mở engine với đồng hồ thật nếu có biến ``SM_BPMN_STATE``."""
    state = os.environ.get(BPMN_ENV)
    if not state:
        return None
    settings = load_scheduler_config(repo.configs).engine
    return Engine(repo.root / state, load_processes(), SystemClock(), settings)


def state_of(request: Request) -> ApiState:
    """Trạng thái gắn với ứng dụng.

    Args:
        request: Request hiện tại.

    Returns:
        Trạng thái.
    """
    state: ApiState = request.app.state.api
    return state


def engine_of(request: Request) -> Engine:
    """Engine BPMN của ứng dụng.

    Args:
        request: Request hiện tại.

    Returns:
        Engine.

    Raises:
        HTTPException: 503 nếu simulator không bật.
    """
    engine = state_of(request).bpmn
    if engine is None:
        raise HTTPException(status_code=503, detail="BPMN simulator chưa bật (SM_BPMN_STATE)")
    return engine


def timer_of(request: Request) -> DbTimer:
    """Bộ đếm thời gian DB của request (middleware tạo sẵn).

    Args:
        request: Request hiện tại.

    Returns:
        Bộ đếm.
    """
    timer: DbTimer = request.state.db_timer
    return timer

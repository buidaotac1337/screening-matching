"""Phân bổ M–N bất đồng bộ: ``POST /assignments`` trả ``batch_id``, ``GET`` lấy kết quả (§4G)."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Final

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from screening_matching.api.state import ApiState, state_of, timer_of
from screening_matching.matching.batch import check_solver, default_solver, run_batch
from screening_matching.matching.config import AssignmentConfig

router = APIRouter()
# Một luồng: các đợt M–N chạy tuần tự, không tranh khóa ghi.
_EXECUTOR: Final = ThreadPoolExecutor(max_workers=1, thread_name_prefix="assign")
_JOBS: dict[str, dict[str, object]] = {}
_LOCK: Final = threading.Lock()


class AssignmentRequest(BaseModel):
    """Thân ``POST /assignments``.

    Attributes:
        solver: ``min_cost_flow``, ``lsa`` hoặc ``cp_sat``; bỏ trống thì CP-SAT khi bật
            ``min_per_jd``, còn lại min-cost flow.
        jd_ids: Chỉ các JD này (mặc định mọi JD đang mở).
        cap: Sức chứa cho mọi JD (mặc định ``cap`` của từng JD).
        max_jobs_per_cv: Ghi đè số vị trí tối đa mỗi ứng viên.
        min_score: Ghi đè ngưỡng điểm.
        min_per_jd: Ghi đè số người tối thiểu mỗi JD (0 = tắt; chỉ CP-SAT).
    """

    solver: str | None = None
    jd_ids: list[str] | None = None
    cap: int | None = Field(None, ge=1, le=1000)
    max_jobs_per_cv: int | None = Field(None, ge=1, le=20)
    min_score: float | None = Field(None, ge=0.0, le=1.0)
    min_per_jd: int | None = Field(None, ge=0, le=1000)

    def config(self, base: AssignmentConfig) -> AssignmentConfig:
        """Cấu hình M–N sau khi áp các giá trị ghi đè.

        Args:
            base: Cấu hình từ ``matching.toml``.

        Returns:
            Cấu hình.
        """
        return replace(
            base,
            cap_override=self.cap,
            max_jobs_per_cv=self.max_jobs_per_cv or base.max_jobs_per_cv,
            min_score=base.min_score if self.min_score is None else self.min_score,
            min_per_jd=base.min_per_jd if self.min_per_jd is None else self.min_per_jd,
        )


def _run(job_id: str, state: ApiState, body: AssignmentRequest, solver: str) -> None:
    """Chạy một đợt và cập nhật trạng thái job."""
    try:
        with state.db.writer() as conn:
            config = body.config(state.env.config.assignment)
            batch_id, solution = run_batch(conn, config, solver, body.jd_ids)
        update: dict[str, object] = {
            "status": "done",
            "batch_id": batch_id,
            "objective": solution.objective,
            "assigned": len(solution.pairs),
            "wall_ms": round(solution.wall_ms, 1),
            "gap": solution.gap,
        }
    except (RuntimeError, ValueError) as error:
        update = {"status": "failed", "error": str(error)}
    with _LOCK:
        _JOBS[job_id].update(update)


@router.post("/assignments", status_code=202)
def create_assignment(request: Request, body: AssignmentRequest) -> dict[str, object]:
    """Đưa một đợt M–N vào hàng đợi.

    Args:
        request: Request.
        body: Tham số đợt.

    Returns:
        Mã job để hỏi kết quả.

    Raises:
        HTTPException: 400 nếu solver không hợp lệ hoặc không giải được ``min_per_jd``.
    """
    state = state_of(request)
    config = body.config(state.env.config.assignment)
    solver = body.solver or default_solver(config)
    try:
        check_solver(config, solver)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    job_id = f"job-{uuid.uuid4().hex[:12]}"
    with _LOCK:
        _JOBS[job_id] = {"job_id": job_id, "status": "running", "solver": solver}
    _EXECUTOR.submit(_run, job_id, state, body, solver)
    return {"batch_id": job_id, "status": "running"}


@router.get("/assignments/{job_id}")
def get_assignment(request: Request, job_id: str) -> dict[str, object]:
    """Trạng thái và kết quả một đợt M–N.

    Args:
        request: Request.
        job_id: Mã job trả về từ ``POST``.

    Returns:
        Trạng thái, và các cặp được chọn khi xong.

    Raises:
        HTTPException: 404 nếu không có job.
    """
    with _LOCK:
        job = dict(_JOBS.get(job_id, {}))
    if not job:
        raise HTTPException(status_code=404, detail=f"không có job {job_id}")
    if job.get("status") == "done":
        conn = state_of(request).db.reader()
        with timer_of(request).measure():
            rows = conn.execute(
                "SELECT cv_id, jd_id, score FROM assignments WHERE batch_id = ?"
                " ORDER BY jd_id, score DESC",
                (job["batch_id"],),
            ).fetchall()
        job["pairs"] = [{"cv_id": r[0], "jd_id": r[1], "score": r[2]} for r in rows]
    return job


@router.get("/assignment-batches/{batch_id}")
def get_batch(request: Request, batch_id: str) -> dict[str, object]:
    """Các cặp của một đợt M–N đã ghi (task "Recruiter duyệt phân bổ" chỉ giữ ``batchId``).

    Args:
        request: Request.
        batch_id: Mã đợt.

    Returns:
        Solver, tổng điểm và các cặp.

    Raises:
        HTTPException: 404 nếu không có đợt.
    """
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        rows = conn.execute(
            "SELECT cv_id, jd_id, score, solver, objective, gap FROM assignments"
            " WHERE batch_id = ? ORDER BY jd_id, score DESC",
            (batch_id,),
        ).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail=f"không có đợt {batch_id}")
    return {
        "batch_id": batch_id,
        "solver": rows[0][3],
        "objective": rows[0][4],
        "gap": rows[0][5],
        "pairs": [{"cv_id": r[0], "jd_id": r[1], "score": r[2]} for r in rows],
    }

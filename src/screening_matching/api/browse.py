"""Endpoint duyệt dữ liệu cho UI: danh sách JD/CV, hồ sơ phễu, file CV gốc (SPEC §4L).

Không trả trường danh tính.
"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

from screening_matching.api.state import state_of, timer_of
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.profile import funnel_profile

router = APIRouter()
MAX_LIST = 500


@router.get("/jds")
def list_jds(
    request: Request, status: Annotated[str, Query(pattern="^(open|closed|all)$")] = "open"
) -> list[dict[str, object]]:
    """JD kèm tiêu đề, sức chứa và số dòng top-K hiện có.

    Args:
        request: Request.
        status: ``open``, ``closed`` hoặc ``all``.

    Returns:
        JD theo mã.
    """
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        rows = conn.execute(
            "SELECT j.jd_id, j.req_json, j.cap, j.status,"
            " (SELECT COUNT(*) FROM match_topk m WHERE m.jd_id = j.jd_id)"
            " FROM jd_requirements j WHERE ? = 'all' OR j.status = ? ORDER BY j.jd_id",
            (status, status),
        ).fetchall()
    result: list[dict[str, object]] = []
    for jd_id, req_json, cap, jd_status, stored in rows:
        req = json.loads(req_json)
        result.append(
            {
                "jd_id": jd_id,
                "title": req.get("title"),
                "seniority": req.get("seniority"),
                "location": req.get("location"),
                "cap": cap,
                "status": jd_status,
                "topk_rows": stored,
            }
        )
    return result


@router.get("/cvs")
def list_cvs(
    request: Request,
    prefix: Annotated[str, Query(max_length=16)] = "cv-t-",
    limit: Annotated[int, Query(ge=1, le=MAX_LIST)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, object]]:
    """CV theo mã, kèm cờ đã có IR (để chọn CV ở màn "Theo dấu").

    Args:
        request: Request.
        prefix: Tiền tố mã CV.
        limit: Số dòng.
        offset: Bỏ qua.

    Returns:
        CV.
    """
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        rows = conn.execute(
            "SELECT d.doc_id, d.mime, d.submitted_at, i.doc_id IS NOT NULL FROM documents d"
            " LEFT JOIN ir_scoring i ON i.doc_id = d.doc_id WHERE d.kind = 'cv'"
            " AND d.doc_id LIKE ? || '%' ORDER BY d.doc_id LIMIT ? OFFSET ?",
            (prefix, limit, offset),
        ).fetchall()
    return [
        {"doc_id": r[0], "mime": r[1], "submitted_at": r[2], "has_ir": bool(r[3])} for r in rows
    ]


@router.get("/jds/{jd_id}/funnel")
def jd_funnel(request: Request, jd_id: str) -> dict[str, object]:
    """Số CV và ms ở mỗi tầng phễu của một JD, cùng trạng thái hàng lazy.

    Args:
        request: Request.
        jd_id: Mã JD.

    Returns:
        Hồ sơ phễu.

    Raises:
        HTTPException: 404 nếu JD không mở.
    """
    state = state_of(request)
    conn = state.db.reader()
    with timer_of(request).measure():
        requirements = load_open_jds(conn, [jd_id])
        if jd_id not in requirements:
            raise HTTPException(status_code=404, detail=f"không có JD đang mở {jd_id}")
        return funnel_profile(conn, state.env, jd_id, requirements[jd_id])


@router.get("/cvs/{cv_id}/file")
def cv_file(request: Request, cv_id: str) -> FileResponse:
    """File gốc PDF/DOCX của CV (cột đầu của màn "Theo dấu").

    Args:
        request: Request.
        cv_id: Mã CV.

    Returns:
        File.

    Raises:
        HTTPException: 404 nếu không có CV hoặc file.
    """
    state = state_of(request)
    row = (
        state.db.reader()
        .execute(
            "SELECT source_path, mime FROM documents WHERE doc_id = ? AND kind = 'cv'", (cv_id,)
        )
        .fetchone()
    )
    root = state.db.path.parent.resolve()
    path = (root / row[0]).resolve() if row is not None else None
    if path is None or not path.is_file() or not path.is_relative_to(root):
        raise HTTPException(status_code=404, detail=f"không có file của {cv_id}")
    return FileResponse(
        path, media_type=row[1], filename=path.name, content_disposition_type="inline"
    )

"""Endpoint tìm kiếm: 1–N đọc cache, N–1 tính trực tiếp, trace một CV (SPEC §4G).

API không trả trường danh tính; xem ``identity.py`` cho màn duyệt.
"""

from __future__ import annotations

import json
from typing import Annotated, Final

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from screening_matching.api.redact import identity_values, redact
from screening_matching.api.state import state_of, timer_of
from screening_matching.matching.n1 import match_cv

router = APIRouter()
MAX_K: Final = 500
# Trường gọn trả mặc định; evidence chỉ trả khi ?detail=1 (giữ payload nhỏ cho p99, B9).
COMPACT_KEYS: Final = ("must_have", "nice_to_have", "years", "seniority", "location", "gate")


@router.get("/health")
def health(request: Request) -> dict[str, object]:
    """Server sống và DB đọc được.

    Args:
        request: Request.

    Returns:
        Trạng thái.
    """
    state = state_of(request)
    with timer_of(request).measure():
        count = state.db.reader().execute("SELECT COUNT(*) FROM jd_requirements").fetchone()[0]
    return {"status": "ok", "jds": count}


@router.get("/manifest")
def manifest(request: Request) -> dict[str, object]:
    """Manifest của lần chạy hiện hành.

    Args:
        request: Request.

    Returns:
        Manifest (rỗng nếu chưa sinh).
    """
    return state_of(request).manifest


class CandidateQuery(BaseModel):
    """Tham số truy vấn 1–N.

    Attributes:
        k: Số ứng viên.
        detail: ``1`` để kèm evidence.
        min_score: Lọc điểm tối thiểu.
        location_ok: Chỉ lấy ứng viên khớp địa điểm (hoặc JD nhận remote).
        all_must: Chỉ lấy ứng viên đủ must-have.
    """

    k: int = Field(50, ge=1, le=MAX_K)
    detail: int = Field(0, ge=0, le=1)
    min_score: float | None = None
    location_ok: bool | None = None
    all_must: bool | None = None


@router.get("/jds/{jd_id}/candidates")
def candidates(
    request: Request, jd_id: str, query: Annotated[CandidateQuery, Query()]
) -> dict[str, object]:
    """1–N: top-K ứng viên của một JD từ ``match_topk`` (quét chỉ mục theo điểm giảm dần).

    Args:
        request: Request.
        jd_id: Mã JD.
        query: Tham số truy vấn.

    Returns:
        Danh sách ứng viên và số CV đang chờ trích xuất lazy.

    Raises:
        HTTPException: 404 nếu không có JD.
    """
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        rows = conn.execute(
            "SELECT cv_id, score, components_json FROM match_topk WHERE jd_id = ?"
            " AND score >= ? AND (? IS NULL OR json_extract(components_json, '$.location') = ?)"
            " AND (? IS NULL OR json_array_length(components_json, '$.missing_must') = 0)"
            " ORDER BY score DESC, cv_id LIMIT ?",
            (
                jd_id,
                query.min_score if query.min_score is not None else -1.0,
                query.location_ok,
                1.0 if query.location_ok else 0.0,
                1 if query.all_must else None,
                query.k,
            ),
        ).fetchall()
        pending = conn.execute(
            "SELECT COUNT(*) FROM lazy_queue WHERE requested_by = ? AND status = 'pending'",
            (jd_id,),
        ).fetchone()[0]
    if (
        not rows
        and conn.execute("SELECT 1 FROM jd_requirements WHERE jd_id = ?", (jd_id,)).fetchone()
        is None
    ):
        raise HTTPException(status_code=404, detail=f"không có JD {jd_id}")
    return {
        "jd_id": jd_id,
        "k": query.k,
        "pending_extractions": pending,
        "items": [_item(row[0], row[1], row[2], detail=bool(query.detail)) for row in rows],
    }


@router.get("/cvs/{cv_id}/jobs")
def jobs(
    request: Request, cv_id: str, k: Annotated[int, Query(ge=1, le=MAX_K)] = 10
) -> dict[str, object]:
    """N–1: chấm trực tiếp CV với mọi JD đang mở (không cần cache).

    Args:
        request: Request.
        cv_id: Mã CV.
        k: Số JD.

    Returns:
        JD phù hợp nhất.

    Raises:
        HTTPException: 404 nếu CV chưa có IR.
    """
    state = state_of(request)
    with timer_of(request).measure():
        matches = match_cv(state.db.reader(), state.env, cv_id, write=False)
    if not matches:
        raise HTTPException(status_code=404, detail=f"CV {cv_id} chưa có IR")
    return {
        "cv_id": cv_id,
        "items": [{"jd_id": m.jd_id, "score": m.score} for m in matches[:k]],
    }


@router.get("/cvs/{cv_id}/trace")
def trace(request: Request, cv_id: str) -> dict[str, object]:
    """Dữ liệu màn "Theo dấu một CV": text, lần trích xuất mới nhất, IR, key từng bước.

    Args:
        request: Request.
        cv_id: Mã CV.

    Returns:
        Trace (không có danh tính; ground truth chỉ khi bật chế độ demo).

    Raises:
        HTTPException: 404 nếu không có CV.
    """
    state = state_of(request)
    conn = state.db.reader()
    with timer_of(request).measure():
        doc = conn.execute(
            "SELECT doc_id, mime, submitted_at FROM documents WHERE doc_id = ? AND kind = 'cv'",
            (cv_id,),
        ).fetchone()
        if doc is None:
            raise HTTPException(status_code=404, detail=f"không có CV {cv_id}")
        text = conn.execute(
            "SELECT text, parser_version FROM doc_text WHERE doc_id = ?", (cv_id,)
        ).fetchone()
        run = conn.execute(
            "SELECT run_id, raw_output, finish_reason, valid, errors_json, tokens_in,"
            " tokens_cached, tokens_out FROM extraction_runs WHERE doc_id = ?"
            " ORDER BY created_at DESC LIMIT 1",
            (cv_id,),
        ).fetchone()
        ir = conn.execute(
            "SELECT ir_json, current_run_id FROM ir_scoring WHERE doc_id = ?", (cv_id,)
        ).fetchone()
        stages = conn.execute(
            "SELECT stage, key, dirty FROM stage_state WHERE doc_id = ?", (cv_id,)
        ).fetchall()
        hidden = identity_values(conn, cv_id)
        truth = None
        if state.show_ground_truth:
            truth = conn.execute(
                "SELECT profile_json FROM gt_cv_profile WHERE cv_id = ?", (cv_id,)
            ).fetchone()
    return {
        "cv_id": cv_id,
        "mime": doc["mime"],
        "submitted_at": doc["submitted_at"],
        "text": None
        if text is None
        else {"text": redact(text[0], hidden), "parser_version": text[1]},
        "extraction": None if run is None else _run(run, hidden),
        "ir": None if ir is None else {"ir": json.loads(ir[0]), "run_id": ir[1]},
        "stages": [{"stage": s[0], "key": s[1], "dirty": bool(s[2])} for s in stages],
        "ground_truth": None if truth is None else _without_identity(json.loads(truth[0])),
    }


def _item(cv_id: str, score: float, components: str, *, detail: bool) -> dict[str, object]:
    """Một dòng kết quả 1–N."""
    parsed = json.loads(components)
    shown = parsed if detail else {key: parsed[key] for key in COMPACT_KEYS if key in parsed}
    return {"cv_id": cv_id, "score": score, "components": shown}


def _run(row: tuple[object, ...], hidden: list[str]) -> dict[str, object]:
    """Lần trích xuất dạng dict, output thô đã che danh tính."""
    keys = (
        "run_id",
        "raw_output",
        "finish_reason",
        "valid",
        "errors",
        "tokens_in",
        "tokens_cached",
        "tokens_out",
    )
    out = dict(zip(keys, row, strict=True))
    out["errors"] = json.loads(str(out["errors"]))
    out["valid"] = bool(out["valid"])
    out["raw_output"] = redact(str(out["raw_output"]), hidden)
    return out


def _without_identity(profile: dict[str, object]) -> dict[str, object]:
    """Ground truth bỏ danh tính (danh tính chỉ xem qua endpoint có audit)."""
    return {key: value for key, value in profile.items() if key != "identity"}

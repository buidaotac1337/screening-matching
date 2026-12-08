"""Danh tính ứng viên cho màn duyệt; mỗi lần mở đều ghi ``audit_log`` (SPEC §4G, §4K)."""

from __future__ import annotations

import json
from typing import Annotated, Final

from fastapi import APIRouter, Header, HTTPException, Query, Request

from screening_matching.api.state import state_of, timer_of
from screening_matching.ingestion.store import now_iso

router = APIRouter()
DEFAULT_ACTOR: Final = "recruiter-demo"
FIELDS: Final = ("full_name", "birth_year", "grad_years", "gender", "phone", "email", "address")


def _audit(request: Request, actor: str, action: str, refs: list[str]) -> None:
    """Ghi một dòng audit cho mỗi đối tượng được mở (không ghi PII, chỉ mã giả danh)."""
    state = state_of(request)
    manifest_hash = state.manifest.get("manifest_hash")
    with timer_of(request).measure(), state.db.writer() as conn:
        conn.executemany(
            "INSERT INTO audit_log (ts, actor, action, object_ref, manifest_hash)"
            " VALUES (?,?,?,?,?)",
            [(now_iso(), actor, action, ref, manifest_hash) for ref in refs],
        )


def _identities(request: Request, cv_ids: list[str]) -> dict[str, dict[str, object]]:
    """Đọc danh tính của các CV."""
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        rows = conn.execute(
            f"SELECT doc_id, {', '.join(FIELDS)} FROM identity_vault"  # noqa: S608 — tên cột là hằng số FIELDS
            " WHERE doc_id IN (SELECT value FROM json_each(?))",
            (json.dumps(cv_ids),),
        ).fetchall()
    out: dict[str, dict[str, object]] = {}
    for row in rows:
        record = dict(zip(FIELDS, list(row)[1:], strict=True))
        record["grad_years"] = json.loads(str(record["grad_years"] or "[]"))
        out[row[0]] = record
    return out


@router.get("/cvs/{cv_id}/identity")
def cv_identity(
    request: Request, cv_id: str, x_actor: Annotated[str, Header()] = DEFAULT_ACTOR
) -> dict[str, object]:
    """Danh tính một CV.

    Args:
        request: Request.
        cv_id: Mã CV.
        x_actor: Người xem (header ``X-Actor``), ghi vào audit.

    Returns:
        Danh tính.

    Raises:
        HTTPException: 404 nếu không có trong identity vault.
    """
    found = _identities(request, [cv_id])
    if cv_id not in found:
        raise HTTPException(status_code=404, detail=f"không có danh tính cho {cv_id}")
    _audit(request, x_actor, "reveal_identity", [cv_id])
    return {"cv_id": cv_id, "identity": found[cv_id]}


@router.get("/jds/{jd_id}/candidates/identity")
def shortlist_identity(
    request: Request,
    jd_id: str,
    k: Annotated[int, Query(ge=1, le=100)] = 10,
    x_actor: Annotated[str, Header()] = DEFAULT_ACTOR,
) -> dict[str, object]:
    """Danh tính của top-K ứng viên một JD (màn duyệt shortlist).

    Args:
        request: Request.
        jd_id: Mã JD.
        k: Số ứng viên.
        x_actor: Người xem, ghi vào audit.

    Returns:
        Danh tính theo hạng.
    """
    conn = state_of(request).db.reader()
    with timer_of(request).measure():
        ids = [
            row[0]
            for row in conn.execute(
                "SELECT cv_id FROM match_topk WHERE jd_id = ? ORDER BY score DESC, cv_id LIMIT ?",
                (jd_id, k),
            )
        ]
    found = _identities(request, ids)
    _audit(request, x_actor, f"reveal_identity:{jd_id}", ids)
    return {"jd_id": jd_id, "items": [{"cv_id": cv, "identity": found.get(cv)} for cv in ids]}

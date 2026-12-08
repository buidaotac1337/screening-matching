"""Điều khiển demo (SPEC §4G, §4L): chạy kịch bản, tua/dừng đồng hồ. Chỉ bật ở chế độ demo."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from screening_matching.demo.session import DemoSession

router = APIRouter()


def demo_of(request: Request) -> DemoSession:
    """Phiên demo của ứng dụng.

    Args:
        request: Request.

    Returns:
        Phiên.

    Raises:
        HTTPException: 404 nếu không chạy ở chế độ demo.
    """
    session: DemoSession | None = getattr(request.app.state, "demo", None)
    if session is None:
        raise HTTPException(status_code=404, detail="chỉ có ở chế độ demo (poe demo)")
    return session


class ClockRequest(BaseModel):
    """Lệnh điều khiển đồng hồ.

    Attributes:
        speed: Giây mô phỏng trên mỗi giây thật.
        paused: Dừng/chạy.
        jump_s: Nhảy tới trước (giây mô phỏng).
    """

    model_config = ConfigDict(extra="forbid")

    speed: float | None = Field(None, gt=0, le=100_000)
    paused: bool | None = None
    jump_s: float | None = Field(None, ge=0, le=30 * 86_400)


@router.get("/demo/status")
def status(request: Request) -> dict[str, object]:
    """Trạng thái kịch bản và đồng hồ (UI hiện nhãn "replay" từ ``mode``).

    Args:
        request: Request.

    Returns:
        Trạng thái.
    """
    return demo_of(request).status()


@router.post("/demo/scenario")
def start_scenario(request: Request) -> dict[str, object]:
    """Bắt đầu kịch bản "Một ngày làm việc" (gọi lại khi đang chạy thì không làm gì).

    Args:
        request: Request.

    Returns:
        Trạng thái.
    """
    session = demo_of(request)
    session.start()
    return session.status()


@router.post("/demo/clock")
def clock(request: Request, body: ClockRequest) -> dict[str, object]:
    """Tua nhanh, dừng hoặc nhảy đồng hồ.

    Args:
        request: Request.
        body: Lệnh.

    Returns:
        Trạng thái.
    """
    session = demo_of(request)
    session.set_clock(speed=body.speed, paused=body.paused, jump_s=body.jump_s)
    return session.status()

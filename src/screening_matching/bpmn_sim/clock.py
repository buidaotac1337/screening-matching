"""Đồng hồ của simulator: thật, tua nhanh (demo) hoặc điều khiển tay (test, mô phỏng rời rạc)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    """Nguồn thời gian của engine."""

    def now(self) -> datetime:
        """Thời điểm hiện tại (có timezone).

        Returns:
            Thời điểm.
        """
        ...


class SystemClock:
    """Giờ hệ thống (UTC)."""

    def now(self) -> datetime:
        """Thời điểm hiện tại.

        Returns:
            Giờ UTC.
        """
        return datetime.now(tz=UTC)


@dataclass(slots=True)
class ManualClock:
    """Đồng hồ chỉ chạy khi gọi ``advance`` (test và mô phỏng sự kiện rời rạc).

    Attributes:
        current: Thời điểm hiện tại.
    """

    current: datetime

    def now(self) -> datetime:
        """Thời điểm hiện tại.

        Returns:
            Thời điểm đang giữ.
        """
        return self.current

    def advance(self, delta: timedelta) -> None:
        """Tiến đồng hồ.

        Args:
            delta: Khoảng tiến (không âm).
        """
        self.current += max(delta, timedelta(0))


@dataclass(slots=True)
class ScaledClock:
    """Đồng hồ tua nhanh cho demo: ``factor`` giây mô phỏng trên mỗi giây thật.

    Attributes:
        origin: Thời điểm mô phỏng lúc bắt đầu.
        factor: Hệ số tua (ví dụ 288 = 1 ngày trong 5 phút).
    """

    origin: datetime
    factor: float
    _started: float = field(default_factory=time.monotonic)
    _offset: timedelta = field(default_factory=timedelta)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def now(self) -> datetime:
        """Thời điểm mô phỏng.

        Returns:
            Thời điểm.
        """
        with self._lock:
            elapsed = (time.monotonic() - self._started) * self.factor
            return self.origin + self._offset + timedelta(seconds=elapsed)

    def set_factor(self, factor: float) -> None:
        """Đổi hệ số tua mà không làm đồng hồ nhảy.

        Args:
            factor: Hệ số mới.
        """
        current = self.now()
        with self._lock:
            self.origin, self._offset = current, timedelta(0)
            self._started, self.factor = time.monotonic(), factor

    def jump(self, delta: timedelta) -> None:
        """Nhảy tới trước (ví dụ để kích hoạt timer ngay).

        Args:
            delta: Khoảng nhảy.
        """
        with self._lock:
            self._offset += max(delta, timedelta(0))

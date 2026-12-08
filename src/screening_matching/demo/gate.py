"""Token bucket theo giờ mô phỏng: giả lập năng lực GPU ở chế độ replay."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime

from screening_matching.bpmn_sim.clock import Clock


@dataclass(slots=True)
class RateGate:
    """Token bucket theo giờ mô phỏng: tối đa ``rate`` job/phút, tích lũy tới ``capacity``.

    Attributes:
        clock: Đồng hồ mô phỏng.
        rate_per_min: Số job mỗi phút mô phỏng.
        capacity: Số token tối đa (số slot).
    """

    clock: Clock
    rate_per_min: float
    capacity: int
    _tokens: float = 0.0
    _last: datetime | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def take(self, most: int) -> int:
        """Lấy tối đa ``most`` token.

        Args:
            most: Số muốn lấy.

        Returns:
            Số token được cấp.
        """
        with self._lock:
            now = self.clock.now()
            if self._last is not None:
                gained = (now - self._last).total_seconds() / 60.0 * self.rate_per_min
                self._tokens = min(self._tokens + gained, float(self.capacity))
            self._last = now
            granted = min(int(self._tokens), most)
            self._tokens -= granted
            return granted

    def refund(self, count: int) -> None:
        """Trả lại token không dùng (không có job để chạy).

        Args:
            count: Số token.
        """
        with self._lock:
            self._tokens = min(self._tokens + count, float(self.capacity))

"""Vòng chạy trong tiến trình: timer, worker theo hàng đợi ưu tiên, recruiter mock.

Dùng cho CLI end-to-end, test và chế độ demo. Với ``ManualClock`` đây là mô phỏng sự kiện rời
rạc: khi không còn việc sẵn sàng, đồng hồ nhảy tới job retry hoặc timer gần nhất.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Final

from screening_matching.bpmn_sim.clock import ManualClock
from screening_matching.bpmn_sim.config import TopicSettings
from screening_matching.bpmn_sim.engine import Engine, LockedJob
from screening_matching.bpmn_sim.recruiter_mock import RecruiterMock
from screening_matching.bpmn_sim.worker import Handler, run_job

LOGGER = logging.getLogger(__name__)
GPU_WORKER: Final = "worker-gpu"
CPU_WORKER: Final = "worker-cpu"


@dataclass(slots=True)
class Runner:
    """Điều phối một vòng làm việc.

    Attributes:
        engine: Engine.
        handlers: Topic → handler.
        topics: Thứ tự ưu tiên và số slot.
        retry_s: Chờ trước lần thử lại.
        recruiter: Recruiter mock, ``None`` nếu người duyệt qua UI.
        outcomes: Đếm kết quả job theo loại.
    """

    engine: Engine
    handlers: dict[str, Handler]
    topics: TopicSettings
    retry_s: int
    recruiter: RecruiterMock | None = None
    outcomes: Counter[str] = field(default_factory=Counter)

    def step(self) -> int:
        """Một vòng: timer, một lô trích xuất theo ưu tiên, job CPU, task duyệt.

        Returns:
            Số việc đã làm (0 = không có gì sẵn sàng).
        """
        return self.step_cpu() + self.extract_batch(GPU_WORKER, self.topics.extract_slots)

    def step_cpu(self) -> int:
        """Phần CPU của một vòng: timer, các topic không dùng GPU, recruiter mock.

        Returns:
            Số việc đã làm.
        """
        work = len(self.engine.fire_timers())
        for topic in self.topics.other:
            for locked in self.engine.acquire(topic, CPU_WORKER, self.topics.extract_slots):
                outcome = run_job(
                    self.engine, CPU_WORKER, locked, self.handlers[topic], self.retry_s
                )
                self.outcomes[outcome] += 1
                work += 1
        if self.recruiter is not None:
            work += self.recruiter.review_open()
        return work

    def run_until_idle(self, clock: ManualClock | None = None, max_steps: int = 100_000) -> int:
        """Chạy tới khi hết việc; với đồng hồ tay thì nhảy tới mốc hẹn giờ kế tiếp.

        Args:
            clock: Đồng hồ tay để nhảy thời gian, ``None`` thì dừng khi hết việc sẵn sàng.
            max_steps: Giới hạn an toàn.

        Returns:
            Số vòng đã chạy.
        """
        for steps in range(1, max_steps + 1):
            if self.step():
                continue
            due = self.engine.next_due() if clock is not None else None
            if clock is None or due is None or not self._has_pending_jobs():
                return steps
            clock.advance(due - clock.now())
        return max_steps

    def extract_batch(self, worker_id: str, limit: int) -> int:
        """Lấy tối đa ``limit`` job trích xuất, hàng ưu tiên cao trước (backfill sau cùng).

        Args:
            worker_id: Mã worker (mỗi luồng GPU của demo một mã).
            limit: Số job tối đa (số slot còn trống).

        Returns:
            Số job đã chạy.
        """
        taken: list[tuple[str, LockedJob]] = []
        for topic in self.topics.extract_priority:
            room = limit - len(taken)
            if room <= 0:
                break
            taken.extend((topic, job) for job in self.engine.acquire(topic, worker_id, room))
        for topic, locked in taken:
            outcome = run_job(self.engine, worker_id, locked, self.handlers[topic], self.retry_s)
            self.outcomes[outcome] += 1
        return len(taken)

    def _has_pending_jobs(self) -> bool:
        """Còn job chờ retry (không tính timer định kỳ, vốn luôn có mốc kế tiếp)."""
        with self.engine.lock:
            row = self.engine.conn.execute(
                "SELECT 1 FROM jobs WHERE status = 'pending' LIMIT 1"
            ).fetchone()
        return row is not None

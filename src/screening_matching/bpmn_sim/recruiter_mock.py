"""Recruiter mock: hoàn thành user task duyệt theo chính sách cấu hình được (SPEC §4H).

Duyệt top-N shortlist (hoặc mọi cặp phân bổ), ghi đè ngẫu nhiên có seed kèm lý do bắt buộc.
Mọi quyết định ghi vào ``review_decisions``. **Không auto-reject**: ứng viên không được chọn
không có dòng quyết định nào, tức vẫn "chưa xử lý".
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass
from typing import Final

from screening_matching.bpmn_sim.config import RecruiterPolicy
from screening_matching.bpmn_sim.engine import Engine
from screening_matching.bpmn_sim.task_store import UserTask, open_tasks

REVIEWER: Final = "recruiter-mock"
SHORTLIST_NODE: Final = "reviewShortlist"
ASSIGNMENT_NODE: Final = "reviewAssignment"


@dataclass(frozen=True, slots=True)
class Decision:
    """Một quyết định duyệt.

    Attributes:
        item_id: ``jd_id:cv_id`` hoặc ``batch_id:cv_id:jd_id``.
        decision: ``approve`` hoặc ``override``.
        reason: Lý do (bắt buộc khi ghi đè).
    """

    item_id: str
    decision: str
    reason: str | None


def record_decisions(
    conn: sqlite3.Connection, reviewer: str, decisions: list[Decision], ts: str
) -> None:
    """Ghi quyết định vào DB chính.

    Args:
        conn: Kết nối ghi.
        reviewer: Người duyệt.
        decisions: Quyết định.
        ts: Thời điểm.
    """
    with conn:
        conn.executemany(
            "INSERT INTO review_decisions (item_id, reviewer, decision, override_reason, ts)"
            " VALUES (?,?,?,?,?)",
            [(d.item_id, reviewer, d.decision, d.reason, ts) for d in decisions],
        )


class RecruiterMock:
    """Tự hoàn thành task duyệt shortlist và duyệt phân bổ.

    Args:
        engine: Engine.
        conn: Kết nối ghi DB chính.
        policy: Chính sách duyệt.
    """

    def __init__(self, engine: Engine, conn: sqlite3.Connection, policy: RecruiterPolicy) -> None:
        """Giữ tham chiếu."""
        self.engine = engine
        self.conn = conn
        self.policy = policy

    def review_open(self) -> int:
        """Duyệt mọi task duyệt đang mở (task xử lý thủ công để cho người).

        Returns:
            Số task đã hoàn thành.
        """
        with self.engine.lock:
            tasks = open_tasks(self.engine.conn)
        done = 0
        for task in tasks:
            if task.node_id == SHORTLIST_NODE:
                items = self._shortlist(task)
            elif task.node_id == ASSIGNMENT_NODE:
                items = self._assignment(task)
            else:
                continue
            decisions = self._decide(task, items)
            record_decisions(self.conn, REVIEWER, decisions, self._ts())
            overrides = sum(1 for d in decisions if d.decision == "override")
            self.engine.complete_task(
                task.id,
                {
                    "reviewer": REVIEWER,
                    "approved": len(decisions) - overrides,
                    "overrides": overrides,
                },
            )
            done += 1
        return done

    def _shortlist(self, task: UserTask) -> list[str]:
        """Top-N ứng viên của JD trong task."""
        jd_id = self._variable(task, "jdId")
        rows = self.conn.execute(
            "SELECT cv_id FROM match_topk WHERE jd_id = ? ORDER BY score DESC, cv_id LIMIT ?",
            (jd_id, self.policy.approve_top_n),
        ).fetchall()
        return [f"{jd_id}:{row[0]}" for row in rows]

    def _assignment(self, task: UserTask) -> list[str]:
        """Các cặp của đợt phân bổ trong task."""
        batch_id = self._variable(task, "batchId")
        rows = self.conn.execute(
            "SELECT cv_id, jd_id FROM assignments WHERE batch_id = ? ORDER BY jd_id, cv_id",
            (batch_id,),
        ).fetchall()
        return [f"{batch_id}:{row[0]}:{row[1]}" for row in rows]

    def _decide(self, task: UserTask, items: list[str]) -> list[Decision]:
        """Duyệt, ghi đè ngẫu nhiên có seed theo task (tái lập được)."""
        rng = random.Random(f"{self.policy.seed}:{task.id}")  # noqa: S311 — mô phỏng có seed
        out: list[Decision] = []
        for item in items:
            if rng.random() < self.policy.override_rate:
                out.append(Decision(item, "override", rng.choice(self.policy.override_reasons)))
            else:
                out.append(Decision(item, "approve", None))
        return out

    def _variable(self, task: UserTask, name: str) -> str:
        """Biến tham chiếu của instance chứa task."""
        with self.engine.lock:
            row = self.engine.conn.execute(
                "SELECT json_extract(variables_json, ?) FROM process_instances WHERE id = ?",
                (f"$.{name}", task.instance_id),
            ).fetchone()
        return "" if row is None or row[0] is None else str(row[0])

    def _ts(self) -> str:
        """Thời điểm theo đồng hồ engine."""
        return self.engine.clock.now().isoformat()

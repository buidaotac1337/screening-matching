"""Chuẩn bị bản sao DB cho demo và benchmark: chọn CV lớp T, xóa IR để mô phỏng CV vừa nộp."""

from __future__ import annotations

import json
import random
import sqlite3

from screening_matching.demo.scenario import OneDayPlan


def t_layer_pool(conn: sqlite3.Connection) -> list[str]:
    """CV lớp T có file gốc và ground truth (replay và LLM đều chạy được).

    Args:
        conn: Kết nối.

    Returns:
        Mã CV đã sắp xếp.
    """
    return [
        row[0]
        for row in conn.execute(
            "SELECT d.doc_id FROM documents d JOIN gt_cv_profile g ON g.cv_id = d.doc_id"
            " WHERE d.kind = 'cv' AND d.doc_id LIKE 'cv-t-%' ORDER BY d.doc_id"
        )
    ]


def forget_ir(conn: sqlite3.Connection, doc_ids: list[str]) -> None:
    """Xóa IR, dòng top-K và hàng lazy của các CV (chỉ dùng trên bản sao).

    Args:
        conn: Kết nối ghi.
        doc_ids: CV.
    """
    payload = json.dumps(doc_ids)
    conn.execute(
        "DELETE FROM match_topk WHERE cv_id IN (SELECT value FROM json_each(?))", (payload,)
    )
    conn.execute(
        "DELETE FROM lazy_queue WHERE doc_id IN (SELECT value FROM json_each(?))", (payload,)
    )
    conn.execute(
        "DELETE FROM ir_scoring WHERE doc_id IN (SELECT value FROM json_each(?))", (payload,)
    )
    conn.commit()


def prepare_one_day(
    conn: sqlite3.Connection, plan: OneDayPlan, unextracted_share: float, seed: int
) -> int:
    """Đưa bản sao về trạng thái đầu ngày.

    CV mới chưa có IR; một phần kho cũ chưa backfill (để phễu có việc lazy); JD được mở chưa
    có shortlist.

    Args:
        conn: Kết nối ghi (bản sao).
        plan: Kịch bản.
        unextracted_share: Tỷ lệ CV kho cũ bị xóa IR.
        seed: Seed.

    Returns:
        Số CV kho cũ bị xóa IR.
    """
    fresh = set(plan.new_cvs)
    archive = [doc_id for doc_id in t_layer_pool(conn) if doc_id not in fresh]
    rng = random.Random(seed)  # noqa: S311 — chọn mẫu có seed
    dropped = rng.sample(archive, int(len(archive) * unextracted_share))
    forget_ir(conn, [*plan.new_cvs, *dropped])
    conn.execute("DELETE FROM match_topk WHERE jd_id = ?", (plan.jd_id,))
    conn.commit()
    return len(dropped)

"""Màn Vận hành (SPEC §4L, §10.3): hàng đợi, throughput, ETA backfill, độ cũ cache, p95 API."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Request

from screening_matching.api.state import state_of, timer_of
from screening_matching.bpmn_sim.engine import Engine

router = APIRouter()
THROUGHPUT_WINDOW_S = 60.0
P95 = 0.95


@router.get("/ops/metrics")
def metrics(request: Request) -> dict[str, object]:
    """Số đo vận hành hiện tại.

    Args:
        request: Request.

    Returns:
        Hàng đợi, throughput, ETA, cache, API, bias, manifest.
    """
    state = state_of(request)
    conn = state.db.reader()
    with timer_of(request).measure():
        data = _data_metrics(conn, state.rate_cv_per_min)
    engine = state.bpmn
    return {
        "queues": None if engine is None else _queues(engine),
        **data,
        "gpu": {"temperature_c": None, "clock_mhz": None, "note": "chưa đo (B11)"},
        "api": _api_latency(list(state.latencies_ms)),
        "bias": _bias_summary(state.results / "bias.json"),
        "manifest_hash": state.manifest.get("manifest_hash"),
    }


def _queues(engine: Engine) -> dict[str, object]:
    """Job theo topic và trạng thái, dead-letter, throughput trích xuất theo giờ mô phỏng."""
    now = engine.clock.now()
    since = (now - timedelta(seconds=THROUGHPUT_WINDOW_S)).isoformat()
    with engine.lock:
        rows = engine.conn.execute(
            "SELECT topic, status, COUNT(*) FROM jobs GROUP BY topic, status"
        ).fetchall()
        dead = engine.conn.execute(
            "SELECT j.id, j.topic, j.error_message, p.business_key FROM jobs j"
            " JOIN process_instances p ON p.id = j.instance_id WHERE j.status = 'dead'"
            " ORDER BY j.id LIMIT 50"
        ).fetchall()
        done = engine.conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status = 'done' AND topic LIKE 'cv-extract-%'"
            " AND updated_at >= ?",
            (since,),
        ).fetchone()[0]
    topics: dict[str, dict[str, int]] = {}
    for topic, status, count in rows:
        topics.setdefault(topic, {})[status] = count
    return {
        "sim_time": now.isoformat(),
        "topics": topics,
        "dead_letter": [
            {"job_id": r[0], "topic": r[1], "error": r[2], "business_key": r[3]} for r in dead
        ],
        "extract_per_sim_min": done * 60.0 / THROUGHPUT_WINDOW_S,
    }


def _data_metrics(conn: sqlite3.Connection, rate: float) -> dict[str, object]:
    """ETA backfill, tok/s thật (chế độ LLM) và độ cũ cache từ DB chính."""
    missing = conn.execute(
        "SELECT COUNT(*) FROM documents WHERE kind = 'cv'"
        " AND doc_id NOT IN (SELECT doc_id FROM ir_scoring)"
    ).fetchone()[0]
    window = timedelta(seconds=THROUGHPUT_WINDOW_S)
    since = (datetime.now(tz=UTC) - window).replace(microsecond=0).isoformat()
    tokens, runs = conn.execute(
        "SELECT COALESCE(SUM(tokens_out), 0), COUNT(*) FROM extraction_runs WHERE created_at >= ?",
        (since,),
    ).fetchone()
    lazy = conn.execute(
        "SELECT COUNT(*), MIN(enqueued_at) FROM lazy_queue WHERE status = 'pending'"
    ).fetchone()
    return {
        "backfill": {
            "cvs_without_ir": missing,
            "rate_cv_per_min": rate,
            "eta_h": round(missing / rate / 60.0, 2) if rate > 0 else None,
        },
        "llm": {
            "cv_per_min": runs * 60.0 / THROUGHPUT_WINDOW_S,
            "output_tok_per_s": tokens / THROUGHPUT_WINDOW_S,
        },
        "cache": {"lazy_pending": lazy[0], "lazy_oldest_enqueued_at": lazy[1]},
    }


def _api_latency(samples: list[float]) -> dict[str, object]:
    """p50/p95 tổng thời gian của các request gần nhất."""
    if not samples:
        return {"requests": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(samples)
    return {
        "requests": len(ordered),
        "p50_ms": round(ordered[len(ordered) // 2], 2),
        "p95_ms": round(ordered[min(int(len(ordered) * P95), len(ordered) - 1)], 2),
    }


def _bias_summary(path: Path) -> dict[str, object] | None:
    """Kết quả bias test mới nhất: thuộc tính nào đạt ngưỡng impact ratio."""
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    summary: dict[str, object] = {"generated_at": data.get("generated_at")}
    for level in ("oracle", "extraction"):
        block = data.get(level)
        if isinstance(block, dict):
            summary[level] = {
                name: item.get("passes") for name, item in block.items() if isinstance(item, dict)
            }
    return summary

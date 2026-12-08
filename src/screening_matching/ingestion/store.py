"""Ghi kết quả parse, trích xuất và chuẩn hóa vào SQLite (một writer, SPEC §4B).

``extraction_runs`` chỉ thêm, không sửa. ``ir_scoring`` và ``identity_vault`` trỏ tới lần trích
xuất hiện hành; ``stage_state`` giữ key của từng bước để biết dòng nào cần tính lại.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from screening_matching.repro.hashing import canonical_json


@dataclass(frozen=True, slots=True)
class ExtractionRecord:
    """Một dòng ``extraction_runs``.

    Attributes:
        run_id: Mã lần chạy.
        doc_id: Mã tài liệu.
        extract_key: Key bước trích xuất.
        manifest_hash: Hash manifest của lần chạy.
        raw_output: Output nguyên văn của model.
        finish_reason: ``stop`` hoặc ``length``.
        valid: Khớp schema.
        errors: Lỗi schema và giá trị không có căn cứ.
        tokens_in: Token prompt phải prefill.
        tokens_cached: Token lấy từ prefix cache.
        tokens_out: Token output.
    """

    run_id: str
    doc_id: str
    extract_key: str
    manifest_hash: str
    raw_output: str
    finish_reason: str
    valid: bool
    errors: dict[str, list[str]]
    tokens_in: int
    tokens_cached: int
    tokens_out: int


def now_iso() -> str:
    """Thời điểm hiện tại, ISO-8601 UTC, đến giây.

    Returns:
        Chuỗi thời gian.
    """
    return datetime.now(tz=UTC).replace(microsecond=0).isoformat()


def save_text(conn: sqlite3.Connection, doc_id: str, text: str, version: str, key: str) -> None:
    """Ghi (hoặc thay) text sau parse và key bước ``text``.

    Args:
        conn: Kết nối ghi.
        doc_id: Mã tài liệu.
        text: Text đã sửa mã hóa.
        version: Phiên bản bộ parse.
        key: ``text_key``.
    """
    conn.execute(
        "INSERT OR REPLACE INTO doc_text (doc_id, text, parser_version, text_key) VALUES (?,?,?,?)",
        (doc_id, text, version, key),
    )
    set_stage(conn, doc_id, "text", key)


def save_extraction(conn: sqlite3.Connection, record: ExtractionRecord) -> None:
    """Thêm một dòng ``extraction_runs`` và cập nhật key bước ``extract``.

    Args:
        conn: Kết nối ghi.
        record: Bản ghi.
    """
    conn.execute(
        "INSERT INTO extraction_runs (run_id, doc_id, extract_key, manifest_hash, raw_output,"
        " finish_reason, valid, errors_json, tokens_in, tokens_cached, tokens_out, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            record.run_id,
            record.doc_id,
            record.extract_key,
            record.manifest_hash,
            record.raw_output,
            record.finish_reason,
            int(record.valid),
            canonical_json(record.errors),
            record.tokens_in,
            record.tokens_cached,
            record.tokens_out,
            now_iso(),
        ),
    )
    set_stage(conn, record.doc_id, "extract", record.extract_key)


@dataclass(frozen=True, slots=True)
class IrRecord:
    """IR đã chuẩn hóa của một CV.

    Attributes:
        doc_id: Mã tài liệu.
        norm_key: Key bước chuẩn hóa.
        run_id: Lần trích xuất sinh ra IR này.
        scoring: Scoring IR.
        identity: Trường danh tính, hoặc ``None`` để giữ nguyên identity vault.
    """

    doc_id: str
    norm_key: str
    run_id: str
    scoring: dict[str, object]
    identity: dict[str, object] | None


def save_ir(conn: sqlite3.Connection, record: IrRecord) -> None:
    """Ghi scoring IR, identity vault và key bước ``norm``; đánh dấu bước ``match`` bẩn.

    Args:
        conn: Kết nối ghi.
        record: IR đã chuẩn hóa.
    """
    conn.execute(
        "INSERT OR REPLACE INTO ir_scoring (doc_id, norm_key, ir_json, current_run_id)"
        " VALUES (?,?,?,?)",
        (record.doc_id, record.norm_key, canonical_json(record.scoring), record.run_id),
    )
    if record.identity is not None:
        _save_identity(conn, record.doc_id, record.identity)
    set_stage(conn, record.doc_id, "norm", record.norm_key)
    conn.execute(
        "UPDATE stage_state SET dirty = 1 WHERE doc_id = ? AND stage = 'match'", (record.doc_id,)
    )


def set_stage(conn: sqlite3.Connection, doc_id: str, stage: str, key: str) -> None:
    """Ghi key mới nhất của một bước và xóa cờ bẩn.

    Args:
        conn: Kết nối ghi.
        doc_id: Mã tài liệu.
        stage: ``text``, ``extract``, ``norm`` hoặc ``match``.
        key: Key của bước.
    """
    conn.execute(
        "INSERT INTO stage_state (doc_id, stage, key, dirty) VALUES (?,?,?,0)"
        " ON CONFLICT (doc_id, stage) DO UPDATE SET key = excluded.key, dirty = 0",
        (doc_id, stage, key),
    )


def _save_identity(conn: sqlite3.Connection, doc_id: str, identity: dict[str, object]) -> None:
    """Ghi trường danh tính trích ra; giữ địa chỉ, giới tính, ảnh đã có nếu model không trả."""
    conn.execute(
        "INSERT INTO identity_vault (doc_id, full_name, birth_year, grad_years, phone, email)"
        " VALUES (?,?,?,?,?,?) ON CONFLICT (doc_id) DO UPDATE SET full_name = excluded.full_name,"
        " birth_year = excluded.birth_year, grad_years = excluded.grad_years,"
        " phone = excluded.phone, email = excluded.email",
        (
            doc_id,
            identity.get("full_name"),
            identity.get("birth_year"),
            json.dumps(identity.get("grad_years", [])),
            identity.get("phone"),
            identity.get("email"),
        ),
    )

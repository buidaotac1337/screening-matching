"""Parse → trích xuất → kiểm → chuẩn hóa → ghi, cho một lô tài liệu (SPEC §2, §4C, §4D).

Model chạy song song trong luồng phụ; mọi thao tác ghi DB ở luồng chính, theo lô (B6).
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.ingestion.extractor import Extractor
from screening_matching.ingestion.ir import split_ir
from screening_matching.ingestion.keys import ExtractIdentity, extract_key, norm_key
from screening_matching.ingestion.parse import parse_document, text_key
from screening_matching.ingestion.store import (
    ExtractionRecord,
    IrRecord,
    save_extraction,
    save_ir,
    save_text,
)
from screening_matching.ingestion.validate import validate_output
from screening_matching.llm.client import ChatResult
from screening_matching.repro.hashing import sha256_text
from screening_matching.skills.normalizer import SkillNormalizer
from screening_matching.telemetry import Outcome, RequestContext, TelemetrySink, llm_record
from screening_matching.typed_mapping import Mapping

_MONTHS_PER_YEAR: Final = 12


@dataclass(frozen=True, slots=True)
class DocInput:
    """Một tài liệu cần xử lý.

    Attributes:
        doc_id: Mã tài liệu.
        path: File gốc.
        mime: Kiểu MIME.
        content_hash: sha256 file gốc.
        submitted_month: Tháng nộp (số tháng kể từ năm 0), mốc "nay" của CV.
    """

    doc_id: str
    path: Path
    mime: str
    content_hash: str
    submitted_month: int


@dataclass(frozen=True, slots=True)
class RunSpec:
    """Cấu hình một lần chạy trích xuất.

    Attributes:
        run_id: Mã lần chạy (mới cho mỗi lần, append-only).
        manifest_hash: Hash manifest.
        identity: Cấu hình quyết định output (để tính ``extract_key``).
        schema: Schema để kiểm lại output.
        normalizer: Bộ chuẩn hóa kỹ năng.
        normalizer_digest: Hash cấu hình chuẩn hóa.
        commit_every: Số tài liệu mỗi transaction.
        model_id: Mã model (ghi vào telemetry).
        concurrency: Số slot song song (ghi vào telemetry).
        telemetry: Nơi ghi telemetry, ``None`` để tắt.
    """

    run_id: str
    manifest_hash: str
    identity: ExtractIdentity
    schema: Mapping
    normalizer: SkillNormalizer
    normalizer_digest: str
    commit_every: int
    model_id: str = ""
    concurrency: int = 1
    telemetry: TelemetrySink | None = None


@dataclass(frozen=True, slots=True)
class DocOutcome:
    """Số đo và kết quả của một tài liệu.

    Attributes:
        doc_id: Mã tài liệu.
        parse_ms: Thời gian parse.
        result: Kết quả gọi model.
        valid: Khớp schema.
        ungrounded: Số giá trị không có căn cứ.
        norm_ms: Thời gian chuẩn hóa + tách IR.
        output_sha256: sha256 output thô (để kiểm tái lập §5.9).
        scoring: Scoring IR đã chuẩn hóa, ``None`` nếu output không hợp lệ.
    """

    doc_id: str
    parse_ms: float
    result: ChatResult
    valid: bool
    ungrounded: int
    norm_ms: float
    output_sha256: str
    scoring: dict[str, object] | None


def month_of(iso_timestamp: str) -> int:
    """Tháng (kể từ năm 0) của một thời điểm ISO-8601.

    Args:
        iso_timestamp: Ví dụ ``2025-09-26T20:32:22Z``.

    Returns:
        ``năm * 12 + tháng - 1``.
    """
    return int(iso_timestamp[:4]) * _MONTHS_PER_YEAR + int(iso_timestamp[5:7]) - 1


def load_documents(conn: sqlite3.Connection, root: Path, doc_ids: list[str]) -> list[DocInput]:
    """Đọc thông tin tài liệu theo danh sách mã (giữ thứ tự).

    Args:
        conn: Kết nối.
        root: Thư mục gốc chứa ``source_path`` (thư mục của file DB).
        doc_ids: Mã cần đọc.

    Returns:
        Tài liệu.
    """
    rows = {
        row["doc_id"]: row
        for row in conn.execute(
            "SELECT doc_id, source_path, mime, content_hash, submitted_at FROM documents"
            " WHERE doc_id IN (SELECT value FROM json_each(?))",
            (json.dumps(doc_ids),),
        )
    }
    return [
        DocInput(
            doc_id=doc_id,
            path=root / rows[doc_id]["source_path"],
            mime=rows[doc_id]["mime"],
            content_hash=rows[doc_id]["content_hash"],
            submitted_month=month_of(rows[doc_id]["submitted_at"]),
        )
        for doc_id in doc_ids
    ]


def parse_all(conn: sqlite3.Connection, docs: list[DocInput]) -> dict[str, tuple[str, str, float]]:
    """Parse mọi tài liệu và ghi ``doc_text``.

    Args:
        conn: Kết nối ghi.
        docs: Tài liệu.

    Returns:
        ``doc_id`` → (text, text_key, ms parse).
    """
    parsed: dict[str, tuple[str, str, float]] = {}
    for doc in docs:
        started = time.perf_counter()
        result = parse_document(doc.path.read_bytes(), doc.mime)
        key = text_key(doc.content_hash, result.parser_version)
        elapsed = (time.perf_counter() - started) * 1000.0
        save_text(conn, doc.doc_id, result.text, result.parser_version, key)
        parsed[doc.doc_id] = (result.text, key, elapsed)
    conn.commit()
    return parsed


def extract_all(
    conn: sqlite3.Connection, extractor: Extractor, spec: RunSpec, docs: list[DocInput]
) -> list[DocOutcome]:
    """Chạy cả lô qua model, kiểm, chuẩn hóa và ghi kết quả.

    Args:
        conn: Kết nối ghi.
        extractor: Bộ trích xuất.
        spec: Cấu hình lần chạy.
        docs: Tài liệu.

    Returns:
        Kết quả theo thứ tự hoàn thành.
    """
    parsed = parse_all(conn, docs)
    by_id = {doc.doc_id: doc for doc in docs}
    outcomes: list[DocOutcome] = []
    items = [(doc.doc_id, parsed[doc.doc_id][0]) for doc in docs]
    for doc_id, result in extractor.extract(items):
        text, key, parse_ms = parsed[doc_id]
        outcomes.append(_store_one(conn, spec, (by_id[doc_id], text, key, parse_ms), result))
        if len(outcomes) % spec.commit_every == 0:
            conn.commit()
    conn.commit()
    return outcomes


def _store_one(
    conn: sqlite3.Connection,
    spec: RunSpec,
    parsed: tuple[DocInput, str, str, float],
    result: ChatResult,
) -> DocOutcome:
    """Kiểm, chuẩn hóa và ghi một kết quả."""
    doc, text, key, parse_ms = parsed
    started = time.perf_counter()
    check = validate_output(result.content, spec.schema, text)
    ex_key = extract_key(key, spec.identity)
    errors = {"schema": list(check.errors), "ungrounded": list(check.ungrounded)}
    timings = result.timings
    save_extraction(
        conn,
        ExtractionRecord(
            run_id=spec.run_id,
            doc_id=doc.doc_id,
            extract_key=ex_key,
            manifest_hash=spec.manifest_hash,
            raw_output=result.content,
            finish_reason=result.finish_reason,
            valid=check.valid,
            errors=errors,
            tokens_in=timings.prompt_n,
            tokens_cached=timings.cache_n,
            tokens_out=timings.predicted_n,
        ),
    )
    scoring: dict[str, object] | None = None
    if check.valid and check.ir is not None:
        split = split_ir(check.ir, spec.normalizer, doc.submitted_month)
        scoring = split.scoring
        save_ir(
            conn,
            IrRecord(
                doc_id=doc.doc_id,
                norm_key=norm_key(ex_key, spec.normalizer_digest),
                run_id=spec.run_id,
                scoring=split.scoring,
                identity=split.identity,
            ),
        )
    output_sha = sha256_text(result.content)
    if spec.telemetry is not None:
        context = RequestContext(
            spec.run_id,
            spec.manifest_hash,
            spec.identity.mode,
            spec.model_id,
            spec.identity.sampling,
            spec.concurrency,
        )
        ungrounded = len(check.ungrounded)
        outcome = Outcome(doc.doc_id, "extract", ex_key, check.valid, ungrounded, output_sha)
        spec.telemetry.write(llm_record(context, outcome, result))
    return DocOutcome(
        doc_id=doc.doc_id,
        parse_ms=parse_ms,
        result=result,
        valid=check.valid,
        ungrounded=len(check.ungrounded),
        norm_ms=(time.perf_counter() - started) * 1000.0,
        output_sha256=output_sha,
        scoring=scoring,
    )

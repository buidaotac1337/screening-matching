"""Handler của từng topic: trích xuất, N–1, phễu 1–N, phân bổ M–N.

Handler chỉ nhận tham chiếu (``docId``, ``jdId``) từ biến process và đọc/ghi DB chính.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from screening_matching.bpmn_sim.engine import LockedJob
from screening_matching.bpmn_sim.worker import BusinessError, Handler, JobPort, TransientError
from screening_matching.gen.oracle_cli import oracle_record
from screening_matching.ingestion.extractor import Extractor
from screening_matching.ingestion.pipeline import RunSpec, extract_all, load_documents
from screening_matching.ingestion.store import save_ir
from screening_matching.llm.http import HttpError
from screening_matching.matching.batch import run_batch
from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.funnel import run_funnel
from screening_matching.matching.n1 import match_cv
from screening_matching.skills.normalizer import SkillNormalizer

EXTRACT_FAILED = "EXTRACT_FAILED"
JD_NOT_FOUND = "JD_NOT_FOUND"
MISSING_VARIABLE = "MISSING_VARIABLE"
LAZY_TOPIC = "cv-extract-lazy"


class ExtractBackend(Protocol):
    """Trích xuất một CV vào ``ir_scoring``; trả khóa cache làm ``idempotency_key``."""

    def extract(self, conn: sqlite3.Connection, doc_id: str) -> str:
        """Trích xuất (hoặc dùng lại kết quả đã có).

        Args:
            conn: Kết nối ghi DB chính.
            doc_id: Mã CV.

        Returns:
            ``norm_key`` của IR hiện hành.
        """
        ...


def cached_key(conn: sqlite3.Connection, doc_id: str) -> str | None:
    """``norm_key`` của IR hiện hành nếu CV đã được trích xuất (job lặp lại là idempotent).

    Args:
        conn: Kết nối.
        doc_id: Mã CV.

    Returns:
        Khóa, hoặc ``None``.
    """
    row = conn.execute("SELECT norm_key FROM ir_scoring WHERE doc_id = ?", (doc_id,)).fetchone()
    return None if row is None else str(row[0])


@dataclass(frozen=True, slots=True)
class ReplayBackend:
    """IR dựng sẵn từ ground truth (demo không cần GPU; UI gắn nhãn "replay").

    Attributes:
        normalizer: Bộ chuẩn hóa kỹ năng.
        keys: (hash bộ sinh, hash cấu hình chuẩn hóa) cho khóa cache.
    """

    normalizer: SkillNormalizer
    keys: tuple[str, str]

    def extract(self, conn: sqlite3.Connection, doc_id: str) -> str:
        """IR oracle của CV.

        Args:
            conn: Kết nối ghi.
            doc_id: Mã CV.

        Returns:
            ``norm_key``.

        Raises:
            BusinessError: Nếu CV không có ground truth.
        """
        hit = cached_key(conn, doc_id)
        if hit is not None:
            return hit
        row = conn.execute(
            "SELECT profile_json FROM gt_cv_profile WHERE cv_id = ?", (doc_id,)
        ).fetchone()
        if row is None:
            raise BusinessError(EXTRACT_FAILED, f"{doc_id}: không có ground truth để replay")
        record = oracle_record(doc_id, json.loads(row[0]), self.normalizer, self.keys)
        save_ir(conn, record)
        conn.commit()
        return record.norm_key


@dataclass(frozen=True, slots=True)
class LlmBackend:
    """Trích xuất thật qua llama-server.

    Attributes:
        data_root: Thư mục chứa file gốc.
        extractor: Bộ trích xuất.
        spec: Cấu hình lần chạy.
    """

    data_root: Path
    extractor: Extractor
    spec: RunSpec

    def extract(self, conn: sqlite3.Connection, doc_id: str) -> str:
        """Parse, gọi model, kiểm và chuẩn hóa một CV.

        Args:
            conn: Kết nối ghi.
            doc_id: Mã CV.

        Returns:
            ``norm_key``.

        Raises:
            TransientError: Nếu model không phản hồi.
            BusinessError: Nếu output không hợp lệ.
        """
        hit = cached_key(conn, doc_id)
        if hit is not None:
            return hit
        docs = load_documents(conn, self.data_root, [doc_id])
        try:
            outcomes = extract_all(conn, self.extractor, self.spec, docs)
        except HttpError as error:
            raise TransientError(str(error)) from error
        if not outcomes or not outcomes[0].valid:
            raise BusinessError(EXTRACT_FAILED, f"{doc_id}: output không hợp lệ")
        key = cached_key(conn, doc_id)
        if key is None:
            raise BusinessError(EXTRACT_FAILED, f"{doc_id}: không ghi được IR")
        return key


@dataclass(slots=True)
class FlakyBackend:
    """Bọc một backend để giả lập lỗi (kịch bản retry → dead-letter → xử lý thủ công).

    Attributes:
        inner: Backend thật.
        transient: Mã CV → số lần lỗi tạm thời trước khi thành công.
        permanent: Mã CV luôn lỗi nghiệp vụ.
    """

    inner: ExtractBackend
    transient: dict[str, int] = field(default_factory=dict)
    permanent: frozenset[str] = frozenset()
    attempts: Counter[str] = field(default_factory=Counter)

    def extract(self, conn: sqlite3.Connection, doc_id: str) -> str:
        """Lỗi theo kịch bản, rồi gọi backend thật.

        Args:
            conn: Kết nối ghi.
            doc_id: Mã CV.

        Returns:
            ``norm_key``.

        Raises:
            TransientError: Trong ``transient[doc_id]`` lần đầu.
            BusinessError: Nếu CV thuộc ``permanent``.
        """
        self.attempts[doc_id] += 1
        if doc_id in self.permanent:
            raise BusinessError(EXTRACT_FAILED, f"{doc_id}: lỗi giả lập")
        if self.attempts[doc_id] <= self.transient.get(doc_id, 0):
            msg = f"{doc_id}: model không phản hồi (giả lập lần {self.attempts[doc_id]})"
            raise TransientError(msg)
        return self.inner.extract(conn, doc_id)


@dataclass(frozen=True, slots=True)
class WorkerDeps:
    """Tài nguyên handler dùng chung.

    Attributes:
        conn: Kết nối ghi DB chính (một writer).
        env: Tài nguyên matching.
        extract: Backend trích xuất.
        port: Cổng tới engine (để khởi tạo instance lazy).
    """

    conn: sqlite3.Connection
    env: MatchEnv
    extract: ExtractBackend
    port: JobPort


def build_handlers(deps: WorkerDeps, extract_topics: tuple[str, ...]) -> dict[str, Handler]:
    """Topic → handler.

    Args:
        deps: Tài nguyên.
        extract_topics: Các topic trích xuất (cùng một handler).

    Returns:
        Bảng handler.
    """

    def extract(locked: LockedJob) -> dict[str, object]:
        doc_id = _ref(locked, "docId")
        key = deps.extract.extract(deps.conn, doc_id)
        deps.conn.execute("UPDATE lazy_queue SET status = 'done' WHERE doc_id = ?", (doc_id,))
        deps.conn.commit()
        return {"idempotency_key": key}

    def match(locked: LockedJob) -> dict[str, object]:
        matches = match_cv(deps.conn, deps.env, _ref(locked, "docId"), write=True)
        return {"enteredTopK": sum(1 for item in matches if item.entered_topk)}

    def funnel(locked: LockedJob) -> dict[str, object]:
        jd_id = _ref(locked, "jdId")
        requirements = load_open_jds(deps.conn, [jd_id])
        if not requirements:
            raise BusinessError(JD_NOT_FOUND, f"không có JD {jd_id}")
        report = run_funnel(deps.conn, deps.env, requirements)[0]
        for doc_id in report.pending:
            deps.port.start(
                "cv_ingestion", {"docId": doc_id, "extractTopic": LAZY_TOPIC}, business_key=doc_id
            )
        return {"shortlisted": len(report.stored), "pendingExtractions": len(report.pending)}

    def assign(_: LockedJob) -> dict[str, object]:
        batch_id, solution = run_batch(deps.conn, deps.env.config.assignment)
        return {"batchId": batch_id, "pairs": len(solution.pairs)}

    handlers: dict[str, Handler] = dict.fromkeys(extract_topics, extract)
    handlers.update({"cv-match-n1": match, "jd-funnel": funnel, "mn-assign": assign})
    return handlers


def _ref(locked: LockedJob, name: str) -> str:
    """Biến tham chiếu bắt buộc của job."""
    value = locked.variables.get(name)
    if not isinstance(value, str):
        raise BusinessError(MISSING_VARIABLE, f"job {locked.job.id} thiếu biến {name}")
    return value

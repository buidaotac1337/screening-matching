"""Đo độ trễ truy vấn FTS5 (tầng T1) trên kho văn bản giả lập 400k (§10.4 mục 5).

Kho chỉ là proxy: mỗi văn bản là chuỗi "từ kỹ năng" lấy theo phân phối Zipf, mô phỏng việc
T1 chỉ index phần kỹ năng/kinh nghiệm. Kỹ năng phổ biến xuất hiện ở phần lớn văn bản, đúng
trường hợp xấu mà điểm nghẽn B7 mô tả.
"""

from __future__ import annotations

import logging
import random
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from benchmarks.capacity.plan import FtsPlan
from benchmarks.capacity.stats import mean, percentile
from screening_matching.storage.connection import connect
from screening_matching.storage.migrate import migrate

LOGGER = logging.getLogger(__name__)
INSERT_BATCH: Final = 10_000
MIB: Final = 1024 * 1024
MS_PER_S: Final = 1000.0
INSERT_SQL: Final = "INSERT INTO doc_fts (doc_id, search_text) VALUES (?, ?)"
TOP_K_SQL: Final = "SELECT doc_id FROM doc_fts WHERE doc_fts MATCH ? ORDER BY rank LIMIT ?"
DB_SUFFIXES: Final = ("", "-wal", "-shm")


@dataclass(frozen=True, slots=True)
class FtsResult:
    """Kết quả đo FTS5.

    Attributes:
        documents: Số văn bản.
        words_per_document: Số từ mỗi văn bản.
        build_s: Thời gian sinh và index kho (giây).
        db_mib: Kích thước file cơ sở dữ liệu (MiB).
        queries: Số truy vấn đã đo.
        top_k: Số kết quả tối đa mỗi truy vấn.
        p50_ms: Trung vị độ trễ.
        p95_ms: Phân vị 95.
        p99_ms: Phân vị 99.
        max_ms: Độ trễ lớn nhất.
        mean_hits: Số kết quả trả về trung bình.
    """

    documents: int
    words_per_document: int
    build_s: float
    db_mib: float
    queries: int
    top_k: int
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    mean_hits: float


@dataclass(frozen=True, slots=True)
class _Corpus:
    """Bộ sinh từ ngẫu nhiên theo Zipf, tái lập được theo seed."""

    rng: random.Random
    vocabulary: list[str]
    cum_weights: list[float]

    def words(self, count: int) -> list[str]:
        """Lấy ``count`` từ (có lặp) theo phân phối Zipf."""
        return self.rng.choices(self.vocabulary, cum_weights=self.cum_weights, k=count)


def zipf_cum_weights(size: int) -> list[float]:
    """Trọng số tích lũy cho phân phối Zipf (tần suất ∝ 1/hạng).

    Args:
        size: Số phần tử.

    Returns:
        Danh sách trọng số tích lũy, dùng cho ``random.choices(cum_weights=...)``.
    """
    total = 0.0
    cumulative: list[float] = []
    for rank in range(1, size + 1):
        total += 1.0 / rank
        cumulative.append(total)
    return cumulative


def build_query(terms: list[str]) -> str:
    """Ghép các từ thành truy vấn FTS5 dạng OR, mỗi từ được đặt trong ngoặc kép.

    Args:
        terms: Các từ kỹ năng (đã khử trùng lặp hay chưa đều được).

    Returns:
        Biểu thức ``MATCH``.
    """
    unique = dict.fromkeys(terms)
    return " OR ".join(f'"{term}"' for term in unique)


def run_fts(plan: FtsPlan, work_dir: Path) -> FtsResult:
    """Sinh kho, index bằng schema thật (migration) rồi đo truy vấn Top-K.

    Args:
        plan: Kế hoạch đo.
        work_dir: Thư mục tạm cho file cơ sở dữ liệu (bị xóa sau khi đo).

    Returns:
        Kết quả đo.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    db_path = work_dir / "fts_probe.sqlite"
    _remove_db(db_path)
    migrate(db_path)
    corpus = _Corpus(
        # Không dùng cho bảo mật; chỉ cần dữ liệu giả lập tái lập được theo seed.
        rng=random.Random(plan.seed),  # noqa: S311
        vocabulary=[f"sk{index:05d}" for index in range(plan.vocabulary_size)],
        cum_weights=zipf_cum_weights(plan.vocabulary_size),
    )
    conn = connect(db_path)
    try:
        started = time.perf_counter()
        _build_corpus(conn, plan, corpus)
        build_s = time.perf_counter() - started
        latencies, hits = _measure_queries(conn, plan, corpus)
    finally:
        conn.close()
    db_mib = db_path.stat().st_size / MIB
    _remove_db(db_path)
    return FtsResult(
        documents=plan.documents,
        words_per_document=plan.words_per_document,
        build_s=build_s,
        db_mib=db_mib,
        queries=plan.queries,
        top_k=plan.top_k,
        p50_ms=percentile(latencies, 50),
        p95_ms=percentile(latencies, 95),
        p99_ms=percentile(latencies, 99),
        max_ms=max(latencies, default=0.0),
        mean_hits=mean(hits),
    )


def _build_corpus(conn: sqlite3.Connection, plan: FtsPlan, corpus: _Corpus) -> None:
    """Chèn văn bản giả lập vào ``doc_fts`` theo lô, mỗi lô một transaction."""
    for start in range(0, plan.documents, INSERT_BATCH):
        stop = min(start + INSERT_BATCH, plan.documents)
        rows = [
            (f"cv{index:07d}", " ".join(corpus.words(plan.words_per_document)))
            for index in range(start, stop)
        ]
        with conn:
            conn.executemany(INSERT_SQL, rows)
    # Gộp segment để đo trạng thái index ổn định, như sau một lần nạp lô ban đêm.
    with conn:
        conn.execute("INSERT INTO doc_fts (doc_fts) VALUES ('optimize')")
    LOGGER.info("fts: đã index %d văn bản", plan.documents)


def _measure_queries(
    conn: sqlite3.Connection, plan: FtsPlan, corpus: _Corpus
) -> tuple[list[float], list[float]]:
    """Chạy truy vấn Top-K, trả về độ trễ (ms) và số kết quả của từng truy vấn."""
    latencies: list[float] = []
    hits: list[float] = []
    for _ in range(plan.queries):
        query = build_query(corpus.words(plan.terms_per_query))
        started = time.perf_counter()
        rows = conn.execute(TOP_K_SQL, (query, plan.top_k)).fetchall()
        latencies.append((time.perf_counter() - started) * MS_PER_S)
        hits.append(float(len(rows)))
    return latencies, hits


def _remove_db(db_path: Path) -> None:
    """Xóa file cơ sở dữ liệu cùng file WAL/SHM nếu có."""
    for suffix in DB_SUFFIXES:
        db_path.with_name(db_path.name + suffix).unlink(missing_ok=True)

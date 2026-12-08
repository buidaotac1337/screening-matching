"""Ghi dữ liệu tổng hợp vào SQLite theo lô, từ một tiến trình duy nhất (SPEC §4B, B6)."""

from __future__ import annotations

import sqlite3
from typing import Final

from screening_matching.gen.build import CvRecord, Row
from screening_matching.gen.model import JobRequirement
from screening_matching.repro.hashing import canonical_json, sha256_json

INSERT_DOCUMENT: Final = (
    "INSERT INTO documents (doc_id, kind, source_path, mime, submitted_at, lang_hint, content_hash)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)
INSERT_TEXT: Final = (
    "INSERT INTO doc_text (doc_id, text, parser_version, text_key) VALUES (?, ?, ?, ?)"
)
INSERT_IDENTITY: Final = (
    "INSERT INTO identity_vault (doc_id, full_name, birth_year, grad_years, gender, phone, email,"
    " address, photo_ref, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
INSERT_NOISE: Final = "INSERT INTO noise_manifest (cv_id, noise_kind, params_json) VALUES (?, ?, ?)"
INSERT_PROFILE: Final = (
    "INSERT INTO gt_cv_profile (cv_id, profile_json, generator_sha256) VALUES (?, ?, ?)"
)
INSERT_JD_REQ: Final = (
    "INSERT INTO jd_requirements (jd_id, req_json, cap, status, jd_key) VALUES (?, ?, ?, ?, ?)"
)
INSERT_GT_JD: Final = "INSERT INTO gt_jd_requirements (jd_id, requirements_json) VALUES (?, ?)"
INSERT_RELEVANCE: Final = (
    "INSERT INTO gt_pair_relevance (jd_id, cv_id, relevance, hard_negative_kind)"
    " VALUES (?, ?, ?, ?)"
)


def write_cvs(conn: sqlite3.Connection, records: list[CvRecord], generator_sha256: str) -> None:
    """Ghi một lô CV trong một transaction.

    Args:
        conn: Kết nối ghi.
        records: Bản ghi CV.
        generator_sha256: Dấu vân tay của bộ sinh.
    """
    with conn:
        conn.executemany(INSERT_DOCUMENT, [record.document for record in records])
        conn.executemany(INSERT_TEXT, [record.text for record in records if record.text])
        conn.executemany(INSERT_IDENTITY, [r.identity for r in records if r.identity])
        conn.executemany(INSERT_NOISE, [row for record in records for row in record.noise])
        conn.executemany(
            INSERT_PROFILE,
            [(r.profile.cv_id, r.profile_json, generator_sha256) for r in records],
        )


def write_jds(conn: sqlite3.Connection, jobs: list[tuple[JobRequirement, str]]) -> None:
    """Ghi JD: văn bản, yêu cầu cho pipeline và bản ground truth.

    Args:
        conn: Kết nối ghi.
        jobs: Các cặp (yêu cầu, text JD).
    """
    documents: list[Row] = []
    texts: list[Row] = []
    requirements: list[Row] = []
    truth: list[Row] = []
    for job, text in jobs:
        req = job.to_dict()
        content_hash = sha256_json({"req": req, "text": text})
        documents.append((job.jd_id, "jd", f"synthetic:jd/{job.jd_id}", "text/plain",
                          job.posted_at, None, content_hash))  # fmt: skip
        texts.append((job.jd_id, text, "synthetic-jd-v1", content_hash))
        requirements.append((job.jd_id, canonical_json(req), job.cap, job.status, sha256_json(req)))
        truth.append((job.jd_id, canonical_json(req)))
    with conn:
        conn.executemany(INSERT_DOCUMENT, documents)
        conn.executemany(INSERT_TEXT, texts)
        conn.executemany(INSERT_JD_REQ, requirements)
        conn.executemany(INSERT_GT_JD, truth)


def write_relevance(conn: sqlite3.Connection, rows: list[Row]) -> None:
    """Ghi nhãn liên quan.

    Args:
        conn: Kết nối ghi.
        rows: Các dòng (jd_id, cv_id, nhãn, loại hard negative).
    """
    with conn:
        conn.executemany(INSERT_RELEVANCE, rows)

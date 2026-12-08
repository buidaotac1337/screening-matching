"""Xếp hạng theo từng cách (heuristic, BM25, ablation) và chấm so với nhãn (SPEC §5.3)."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from benchmarks.matching.metrics import RELEVANT, summarize
from screening_matching.gen.oracle_cli import oracle_record
from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import build_cv_matrix, build_jd_matrix
from screening_matching.matching.fts import build_query, t1_search, window_start_rowid
from screening_matching.matching.funnel import jd_skills
from screening_matching.matching.scoring import COMPONENTS, score_matrix, top_k
from screening_matching.repro.hashing import canonical_json
from screening_matching.skills.config import build_normalizer
from screening_matching.typed_mapping import Mapping

RANK_DEPTH = 500


@dataclass(frozen=True, slots=True)
class Universe:
    """Tập CV được xét và nhãn của chúng.

    Attributes:
        rows: ``(doc_id, ir_json)`` của các CV có IR.
        labels: Mã JD → (mã CV → nhãn), chỉ gồm CV trong tập.
    """

    rows: list[tuple[str, str]]
    labels: dict[str, dict[str, int]]


def load_labels(conn: sqlite3.Connection, members: set[str]) -> dict[str, dict[str, int]]:
    """Nhãn liên quan của các CV trong tập (vắng mặt = 0).

    Args:
        conn: Kết nối.
        members: Mã CV trong tập.

    Returns:
        Mã JD → (mã CV → nhãn).
    """
    labels: dict[str, dict[str, int]] = defaultdict(dict)
    for jd_id, cv_id, relevance in conn.execute(
        "SELECT jd_id, cv_id, relevance FROM gt_pair_relevance"
    ):
        if cv_id in members:
            labels[jd_id][cv_id] = int(relevance)
    return dict(labels)


def heuristic_rankings(
    env: MatchEnv,
    rows: list[tuple[str, str]],
    requirements: dict[str, Mapping],
    disabled: frozenset[str] = frozenset(),
) -> dict[str, list[str]]:
    """Xếp hạng bằng heuristic T2 trên toàn bộ tập.

    Args:
        env: Tài nguyên matching.
        rows: Dòng IR.
        requirements: Yêu cầu JD.
        disabled: Thành phần tắt (ablation).

    Returns:
        Mã JD → mã CV theo hạng (tối đa ``RANK_DEPTH``).
    """
    vocab = env.vocabulary()
    jds = build_jd_matrix(requirements, vocab)
    cvs = build_cv_matrix(rows, vocab)
    parts = score_matrix(cvs, jds, env.config.weights, disabled=disabled)
    return {
        jds.jd_ids[col]: [cvs.doc_ids[row] for row in ranked]
        for col, ranked in enumerate(top_k(parts.score, RANK_DEPTH))
    }


def bm25_rankings(
    conn: sqlite3.Connection,
    env: MatchEnv,
    requirements: dict[str, Mapping],
    since: str | None,
    depth: int,
) -> dict[str, list[str]]:
    """Xếp hạng chỉ bằng BM25 (T1).

    Args:
        conn: Kết nối.
        env: Tài nguyên matching.
        requirements: Yêu cầu JD.
        since: Mốc đầu cửa sổ T0 (``None`` = cả kho).
        depth: Số kết quả mỗi JD.

    Returns:
        Mã JD → mã CV theo hạng.
    """
    min_rowid = window_start_rowid(conn, since)
    return {
        jd_id: t1_search(
            conn, build_query(jd_skills(req), env.taxonomy, env.symbols), min_rowid, depth
        )
        for jd_id, req in requirements.items()
    }


def ablation_report(
    env: MatchEnv, universe: Universe, requirements: dict[str, Mapping]
) -> dict[str, object]:
    """Heuristic đầy đủ và từng biến thể tắt một thành phần.

    Args:
        env: Tài nguyên matching.
        universe: Tập CV và nhãn.
        requirements: Yêu cầu JD.

    Returns:
        Tên biến thể → metric.
    """
    variants = {"full": frozenset[str]()}
    variants.update({f"no_{name}": frozenset({name}) for name in (*COMPONENTS, "gate")})
    return {
        name: summarize(heuristic_rankings(env, universe.rows, requirements, off), universe.labels)
        for name, off in variants.items()
    }


def t1_recall(
    rankings: dict[str, list[str]], labels: dict[str, dict[str, int]], ks: list[int]
) -> dict[str, float]:
    """Recall của T1 với CV nhãn ≥ 2 ở các mức K, cộng số CV nhãn ≥ 2 bị rơi.

    Args:
        rankings: Xếp hạng BM25 (đủ sâu cho K lớn nhất).
        labels: Nhãn.
        ks: Các mức K.

    Returns:
        ``recall@K`` trung bình và tổng số CV phù hợp bị rơi ở K lớn nhất.
    """
    out: dict[str, float] = {}
    for k in ks:
        values = []
        for jd_id, ranking in rankings.items():
            relevant = {d for d, rel in labels.get(jd_id, {}).items() if rel >= RELEVANT}
            if relevant:
                values.append(len(relevant.intersection(ranking[:k])) / len(relevant))
        out[f"recall@{k}"] = round(sum(values) / len(values), 4) if values else 1.0
    top = max(ks)
    out[f"dropped_relevant@{top}"] = float(
        sum(
            len({d for d, rel in labels.get(jd, {}).items() if rel >= RELEVANT} - set(r[:top]))
            for jd, r in rankings.items()
        )
    )
    return out


def oracle_rows(
    conn: sqlite3.Connection, configs: Path, doc_ids: list[str]
) -> list[tuple[str, str]]:
    """IR oracle (từ ground truth) của các CV, dạng dòng ``(doc_id, ir_json)``.

    Args:
        conn: Kết nối.
        configs: Thư mục ``configs/``.
        doc_ids: Mã CV.

    Returns:
        Dòng IR oracle.
    """
    normalizer, digest = build_normalizer(configs, None)
    rows = conn.execute(
        "SELECT cv_id, profile_json, generator_sha256 FROM gt_cv_profile"
        " WHERE cv_id IN (SELECT value FROM json_each(?)) ORDER BY cv_id",
        (json.dumps(doc_ids),),
    )
    return [
        (
            cv_id,
            canonical_json(
                oracle_record(cv_id, json.loads(text), normalizer, (sha, digest)).scoring
            ),
        )
        for cv_id, text, sha in rows
    ]

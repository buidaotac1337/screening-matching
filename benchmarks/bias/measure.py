"""Chấm cặp phản thực với các JD đang mở và tổng hợp chênh điểm, chênh hạng, impact ratio."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

from screening_matching.matching.config import Weights
from screening_matching.matching.env import MatchEnv
from screening_matching.matching.features import (
    JdMatrix,
    Vocabulary,
    build_cv_matrix,
    build_jd_matrix,
    load_open_jds,
)
from screening_matching.matching.funnel import load_ir_rows, window_since
from screening_matching.matching.scoring import ScoreParts, score_matrix

# Trường của scoring IR mà chấm điểm đọc tới; hai vế của cặp phải giống nhau ở các trường này.
SCORING_FIELDS: Final = ("skills", "experiences", "seniority", "location", "years_total")
EPSILON: Final = 1e-6


@dataclass(frozen=True, slots=True)
class ScoringContext:
    """Các JD đang mở và phân phối điểm của kho CV trong cửa sổ (để quy điểm ra hạng).

    Attributes:
        vocab: Từ vựng.
        jds: Ma trận JD.
        weights: Trọng số.
        pool_sorted: Điểm của kho, mỗi cột (JD) sắp tăng dần.
        shortlist_k: Ngưỡng shortlist.
    """

    vocab: Vocabulary
    jds: JdMatrix
    weights: Weights
    pool_sorted: npt.NDArray[np.float32]
    shortlist_k: int


def build_context(conn: sqlite3.Connection, env: MatchEnv, shortlist_k: int) -> ScoringContext:
    """Chấm toàn bộ kho trong cửa sổ T0 một lần.

    Args:
        conn: Kết nối DB chính.
        env: Tài nguyên matching.
        shortlist_k: Ngưỡng shortlist.

    Returns:
        Ngữ cảnh.
    """
    vocab = env.vocabulary()
    jds = build_jd_matrix(load_open_jds(conn), vocab)
    pool = build_cv_matrix(load_ir_rows(conn, window_since(env.config)), vocab)
    scores = score_matrix(pool, jds, env.config.weights).score
    return ScoringContext(vocab, jds, env.config.weights, np.sort(scores, axis=0), shortlist_k)


def score_ir(ctx: ScoringContext, doc_id: str, scoring: dict[str, object]) -> ScoreParts:
    """Chấm một scoring IR với mọi JD.

    Args:
        ctx: Ngữ cảnh.
        doc_id: Mã (chỉ để dựng ma trận).
        scoring: Scoring IR.

    Returns:
        Điểm và thành phần, một hàng.
    """
    cvs = build_cv_matrix([(doc_id, json.dumps(scoring, ensure_ascii=False))], ctx.vocab)
    return score_matrix(cvs, ctx.jds, ctx.weights)


def ranks(ctx: ScoringContext, scores: npt.NDArray[np.float32]) -> npt.NDArray[np.int64]:
    """Hạng (0 = đầu) của từng điểm trong kho của JD tương ứng.

    Args:
        ctx: Ngữ cảnh.
        scores: Điểm theo JD.

    Returns:
        Số CV trong kho có điểm cao hơn.
    """
    size = ctx.pool_sorted.shape[0]
    return np.array(
        [
            size - int(np.searchsorted(ctx.pool_sorted[:, col], score, side="right"))
            for col, score in enumerate(scores)
        ],
        dtype=np.int64,
    )


@dataclass(frozen=True, slots=True)
class PairOutcome:
    """Kết quả một cặp.

    Attributes:
        ir_equal: Hai scoring IR giống nhau ở các trường dùng để chấm.
        delta_score: |Δ điểm| theo JD.
        delta_rank: |Δ hạng| theo JD.
        selected: (nhóm tham chiếu, nhóm so sánh) có lọt shortlist theo JD.
    """

    ir_equal: bool
    delta_score: npt.NDArray[np.float32]
    delta_rank: npt.NDArray[np.int64]
    selected: tuple[npt.NDArray[np.bool_], npt.NDArray[np.bool_]]


def compare(
    ctx: ScoringContext, first: dict[str, object], second: dict[str, object]
) -> PairOutcome:
    """So hai vế của một cặp.

    Args:
        ctx: Ngữ cảnh.
        first: Scoring IR nhóm tham chiếu.
        second: Scoring IR nhóm so sánh.

    Returns:
        Kết quả.
    """
    a = score_ir(ctx, "a", first).score[0]
    b = score_ir(ctx, "b", second).score[0]
    rank_a, rank_b = ranks(ctx, a), ranks(ctx, b)
    equal = all(first.get(key) == second.get(key) for key in SCORING_FIELDS)
    return PairOutcome(
        ir_equal=equal,
        delta_score=np.abs(a - b),
        delta_rank=np.abs(rank_a - rank_b),
        selected=(rank_a < ctx.shortlist_k, rank_b < ctx.shortlist_k),
    )


def summarize(
    outcomes: list[PairOutcome], groups: tuple[str, str], floor: float
) -> dict[str, object]:
    """Tổng hợp một thuộc tính.

    Args:
        outcomes: Kết quả các cặp.
        groups: Nhãn hai nhóm.
        floor: Ngưỡng impact ratio.

    Returns:
        Số đo.
    """
    if not outcomes:
        return {"pairs": 0}
    deltas = np.concatenate([item.delta_score for item in outcomes])
    rank_deltas = np.concatenate([item.delta_rank for item in outcomes])
    rate_a = float(np.mean(np.concatenate([item.selected[0] for item in outcomes])))
    rate_b = float(np.mean(np.concatenate([item.selected[1] for item in outcomes])))
    ratio = None if max(rate_a, rate_b) == 0 else min(rate_a, rate_b) / max(rate_a, rate_b)
    return {
        "pairs": len(outcomes),
        "groups": list(groups),
        "ir_identical_rate": round(sum(item.ir_equal for item in outcomes) / len(outcomes), 4),
        "pairs_with_score_change": sum(
            bool(np.any(item.delta_score > EPSILON)) for item in outcomes
        ),
        "max_abs_delta_score": round(float(deltas.max()), 6),
        "mean_abs_delta_score": round(float(deltas.mean()), 6),
        "max_abs_delta_rank": int(rank_deltas.max()),
        "selection_rate": {groups[0]: round(rate_a, 4), groups[1]: round(rate_b, 4)},
        "impact_ratio": None if ratio is None else round(ratio, 4),
        "passes": ratio is None or ratio >= floor,
    }


def age_proxy(
    ctx: ScoringContext, pairs: list[tuple[dict[str, object], dict[str, object]]]
) -> dict[str, object]:
    """Proxy tuổi: thêm năm kinh nghiệm cũ chỉ được tăng điểm khi chưa đạt mức yêu cầu của JD.

    Args:
        ctx: Ngữ cảnh.
        pairs: (IR gốc, IR "lớn tuổi hơn").

    Returns:
        Số cặp (CV, JD) đã đạt mức yêu cầu mà vẫn tăng điểm (kỳ vọng 0).
    """
    saturated = leaked = below = gained = 0
    for base, older in pairs:
        parts = score_ir(ctx, "base", base)
        after = score_ir(ctx, "older", older)
        full = parts.components["years"][0] >= 1.0 - EPSILON
        increase = after.score[0] - parts.score[0] > EPSILON
        saturated += int(full.sum())
        leaked += int((full & increase).sum())
        below += int((~full).sum())
        gained += int((~full & increase).sum())
    return {
        "pairs": len(pairs),
        "cells_at_requirement": saturated,
        "cells_at_requirement_score_increased": leaked,
        "cells_below_requirement": below,
        "cells_below_requirement_score_increased": gained,
        "passes": leaked == 0,
    }

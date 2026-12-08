"""Heuristic T2 vector hóa: điểm CV × JD = tổ hợp các thành phần, cổng must-have là mask (§4E).

Thuần tính toán (không I/O). Mọi thành phần nằm trong ``[0, 1]`` và tổng trọng số bằng 1, nên
điểm cũng nằm trong ``[0, 1]``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

import numpy as np
from scipy import sparse

from screening_matching.matching.config import Weights
from screening_matching.matching.features import UNKNOWN, CvMatrix, FloatArray, JdMatrix

COMPONENTS: Final = ("must_have", "nice_to_have", "years", "seniority", "location")
_MONTHS_PER_YEAR: Final = 12.0


@dataclass(frozen=True, slots=True)
class ScoreParts:
    """Điểm và các thành phần, mỗi mảng có dạng (số CV, số JD).

    Attributes:
        score: Điểm cuối.
        gate: Hệ số cổng must-have.
        components: Tên thành phần → giá trị.
        missing_must: Số must-have thiếu.
        relevant_years: Số năm liên quan.
    """

    score: FloatArray
    gate: FloatArray
    components: dict[str, FloatArray]
    missing_must: FloatArray
    relevant_years: FloatArray


def score_matrix(
    cvs: CvMatrix, jds: JdMatrix, weights: Weights, *, disabled: frozenset[str] = frozenset()
) -> ScoreParts:
    """Chấm mọi cặp (CV, JD).

    Args:
        cvs: Ma trận CV.
        jds: Ma trận JD.
        weights: Trọng số.
        disabled: Thành phần bị tắt (ablation §5.3); ``gate`` tắt cổng must-have.

    Returns:
        Điểm và thành phần.
    """
    must_total = np.asarray(jds.must.sum(axis=0), dtype=np.float32).ravel()
    nice_total = np.asarray(jds.nice.sum(axis=0), dtype=np.float32).ravel()
    must_hit = _dense(cvs.skills @ jds.must)
    nice_hit = _dense(cvs.skills @ jds.nice)
    missing = must_total[None, :] - must_hit
    years = relevant_years(cvs, jds)
    components = {
        "must_have": _ratio(must_hit, must_total),
        "nice_to_have": _ratio(nice_hit, nice_total),
        "years": np.minimum(years / np.maximum(jds.min_years, weights.floor_years)[None, :], 1.0),
        "seniority": seniority_component(cvs, jds, weights),
        "location": location_component(cvs, jds),
    }
    if "gate" in disabled:
        gate = np.ones_like(missing)
    elif weights.gate_mode == "zero":
        gate = (missing <= 0).astype(np.float32)
    else:
        gate = np.power(np.float32(1.0 - weights.penalty_per_missing), missing).astype(np.float32)
    total = np.zeros_like(missing)
    for name in COMPONENTS:
        if name not in disabled:
            total += np.float32(getattr(weights, name)) * components[name]
    return ScoreParts(
        score=(total * gate).astype(np.float32),
        gate=gate,
        components=components,
        missing_must=missing,
        relevant_years=years,
    )


def relevant_years(cvs: CvMatrix, jds: JdMatrix) -> FloatArray:
    """Số năm của các công việc có dùng ít nhất một kỹ năng must/nice của JD.

    Args:
        cvs: Ma trận CV.
        jds: Ma trận JD.

    Returns:
        Mảng (số CV, số JD).
    """
    wanted = (jds.must + jds.nice).tocsc()
    job_hit = _dense(cvs.jobs @ wanted) > 0
    months = cvs.cv_jobs @ (job_hit * cvs.job_months[:, None])
    return (np.asarray(months, dtype=np.float32) / _MONTHS_PER_YEAR).astype(np.float32)


def seniority_component(cvs: CvMatrix, jds: JdMatrix, weights: Weights) -> FloatArray:
    """1 khi đúng cấp, trừ ``step_penalty`` mỗi bậc lệch; CV không rõ cấp nhận ``unknown_score``.

    Args:
        cvs: Ma trận CV.
        jds: Ma trận JD.
        weights: Trọng số.

    Returns:
        Mảng (số CV, số JD).
    """
    gap = np.abs(cvs.seniority[:, None] - jds.seniority[None, :]).astype(np.float32)
    value = np.clip(1.0 - weights.step_penalty * gap, 0.0, 1.0)
    unknown = (cvs.seniority[:, None] == UNKNOWN) | (jds.seniority[None, :] == UNKNOWN)
    return np.where(unknown, np.float32(weights.unknown_score), value).astype(np.float32)


def location_component(cvs: CvMatrix, jds: JdMatrix) -> FloatArray:
    """1 khi trùng nơi làm việc mong muốn, hoặc JD nhận làm từ xa.

    Args:
        cvs: Ma trận CV.
        jds: Ma trận JD.

    Returns:
        Mảng (số CV, số JD).
    """
    same = (cvs.location[:, None] == jds.location[None, :]) & (cvs.location[:, None] != UNKNOWN)
    result: FloatArray = (same | jds.remote_ok[None, :]).astype(np.float32)
    return result


def top_k(scores: FloatArray, k: int) -> list[list[int]]:
    """Chỉ số hàng của top-K mỗi cột, điểm giảm dần (hòa thì hàng nhỏ trước, tất định).

    Args:
        scores: Mảng (số CV, số JD).
        k: Số phần tử.

    Returns:
        Danh sách theo cột.
    """
    result: list[list[int]] = []
    rows = scores.shape[0]
    for col in range(scores.shape[1]):
        column = scores[:, col]
        keep = min(k, rows)
        part = np.argpartition(-column, keep - 1)[:keep] if keep else np.array([], dtype=np.int64)
        ordered = sorted(part.tolist(), key=lambda row: (-float(column[row]), row))
        result.append(ordered)
    return result


def _ratio(hit: FloatArray, total: FloatArray) -> FloatArray:
    """``hit / total`` theo cột; cột không có yêu cầu cho 1."""
    safe = np.maximum(total, 1.0)[None, :]
    return np.where(total[None, :] > 0, hit / safe, 1.0).astype(np.float32)


def _dense(matrix: sparse.csr_matrix) -> FloatArray:
    """Kết quả nhân ma trận thưa về mảng dày float32."""
    result: FloatArray = np.asarray(matrix.toarray(), dtype=np.float32)
    return result

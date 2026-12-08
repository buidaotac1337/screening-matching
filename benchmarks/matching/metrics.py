"""Metric xếp hạng: NDCG@k, Recall@k, AP (SPEC §5.3). Thuần tính toán."""

from __future__ import annotations

import math
from typing import Final

# Nhãn ≥ 2 là "phù hợp" khi tính recall và AP; NDCG dùng nhãn 0–3 có trọng số.
RELEVANT: Final = 2


def dcg(gains: list[int]) -> float:
    """DCG với gain ``2^rel - 1``.

    Args:
        gains: Nhãn theo thứ tự xếp hạng.

    Returns:
        DCG.
    """
    return float(sum((2**rel - 1) / math.log2(pos + 2) for pos, rel in enumerate(gains)))


def ndcg_at(ranking: list[str], labels: dict[str, int], k: int) -> float:
    """NDCG@k so với thứ tự lý tưởng trên toàn bộ nhãn.

    Args:
        ranking: Mã CV theo hạng.
        labels: Mã CV → nhãn (vắng mặt = 0).
        k: Ngưỡng.

    Returns:
        NDCG trong ``[0, 1]``.
    """
    ideal = dcg(sorted(labels.values(), reverse=True)[:k])
    if ideal == 0:
        return 0.0
    return dcg([labels.get(doc, 0) for doc in ranking[:k]]) / ideal


def recall_at(ranking: list[str], labels: dict[str, int], k: int) -> float:
    """Tỷ lệ CV có nhãn ≥ 2 nằm trong top-k.

    Args:
        ranking: Mã CV theo hạng.
        labels: Mã CV → nhãn.
        k: Ngưỡng.

    Returns:
        Recall trong ``[0, 1]``; ``1`` khi không có CV phù hợp nào.
    """
    relevant = {doc for doc, rel in labels.items() if rel >= RELEVANT}
    if not relevant:
        return 1.0
    return len(relevant.intersection(ranking[:k])) / len(relevant)


def average_precision(ranking: list[str], labels: dict[str, int]) -> float:
    """AP nhị phân (nhãn ≥ 2) trên danh sách xếp hạng, chia cho tổng số CV phù hợp.

    Args:
        ranking: Mã CV theo hạng (có thể đã cắt ở K).
        labels: Mã CV → nhãn.

    Returns:
        AP trong ``[0, 1]``.
    """
    total = sum(1 for rel in labels.values() if rel >= RELEVANT)
    if total == 0:
        return 0.0
    hits = 0
    score = 0.0
    for pos, doc in enumerate(ranking, start=1):
        if labels.get(doc, 0) >= RELEVANT:
            hits += 1
            score += hits / pos
    return score / total


def summarize(
    rankings: dict[str, list[str]], labels: dict[str, dict[str, int]]
) -> dict[str, float]:
    """Trung bình các metric trên mọi JD.

    Args:
        rankings: Mã JD → xếp hạng.
        labels: Mã JD → nhãn của các CV trong tập xét.

    Returns:
        ``ndcg@10``, ``ndcg@20``, ``recall@50``, ``recall@100``, ``map``.
    """
    jds = sorted(rankings)
    if not jds:
        return {}
    rows = [
        (
            ndcg_at(rankings[jd], labels.get(jd, {}), 10),
            ndcg_at(rankings[jd], labels.get(jd, {}), 20),
            recall_at(rankings[jd], labels.get(jd, {}), 50),
            recall_at(rankings[jd], labels.get(jd, {}), 100),
            average_precision(rankings[jd], labels.get(jd, {})),
        )
        for jd in jds
    ]
    names = ("ndcg@10", "ndcg@20", "recall@50", "recall@100", "map")
    return {name: round(sum(r[i] for r in rows) / len(rows), 4) for i, name in enumerate(names)}

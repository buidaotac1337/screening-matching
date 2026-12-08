"""Thống kê đơn giản dùng chung cho các phép đo."""

from __future__ import annotations

import math


def percentile(values: list[float], q: float) -> float:
    """Phân vị theo phương pháp nearest-rank.

    Args:
        values: Mẫu (không cần sắp xếp trước).
        q: Phân vị trong khoảng ``(0, 100]``.

    Returns:
        Giá trị phân vị; ``0.0`` nếu mẫu rỗng.

    Raises:
        ValueError: Nếu ``q`` nằm ngoài ``(0, 100]``.
    """
    if not 0 < q <= 100:  # noqa: PLR2004 - biên của phân vị
        msg = f"phân vị phải trong (0, 100], nhận {q}"
        raise ValueError(msg)
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = math.ceil(q / 100 * len(ordered))
    return ordered[rank - 1]


def mean(values: list[float]) -> float:
    """Trung bình cộng; ``0.0`` nếu mẫu rỗng.

    Args:
        values: Mẫu.

    Returns:
        Giá trị trung bình.
    """
    return sum(values) / len(values) if values else 0.0


def ratio(part: int, total: int) -> float:
    """Tỷ lệ ``part / total``; ``0.0`` nếu ``total`` bằng 0.

    Args:
        part: Tử số.
        total: Mẫu số.

    Returns:
        Tỷ lệ trong ``[0, 1]`` khi ``part <= total``.
    """
    return part / total if total else 0.0

"""RNG tất định theo từng thực thể và các phép rút ngẫu nhiên dùng chung."""

from __future__ import annotations

import math
import random


def entity_rng(seed: int, kind: str, index: int | str) -> random.Random:
    """RNG riêng cho một thực thể.

    Mỗi CV/JD có RNG tạo từ ``(seed, loại, chỉ số)`` thay vì dùng chung một luồng. Nhờ vậy CV
    thứ ``i`` giống hệt nhau dù sinh 5k hay 400k CV, và có thể sinh song song theo khối.

    Args:
        seed: Seed gốc trong ``generator.toml``.
        kind: Loại thực thể (``cv-s``, ``jd``...).
        index: Chỉ số hoặc mã thực thể.

    Returns:
        RNG đã khởi tạo.
    """
    return random.Random(f"{seed}:{kind}:{index}")  # noqa: S311 -- dữ liệu tổng hợp, cần tất định chứ không cần an toàn mật mã


def weighted_choice(rng: random.Random, weights: dict[str, float]) -> str:
    """Rút một khóa theo trọng số.

    Args:
        rng: RNG.
        weights: Khóa → trọng số dương (thứ tự khóa phải cố định).

    Returns:
        Khóa được chọn.
    """
    keys = list(weights)
    return rng.choices(keys, weights=[weights[key] for key in keys])[0]


def lognormal_int(rng: random.Random, median: float, sigma: float, bounds: tuple[int, int]) -> int:
    """Rút số nguyên log-normal có trung vị cho trước, kẹp trong khoảng.

    Args:
        rng: RNG.
        median: Trung vị.
        sigma: Độ lệch chuẩn của log.
        bounds: (nhỏ nhất, lớn nhất).

    Returns:
        Số nguyên trong ``bounds``.
    """
    value = rng.lognormvariate(math.log(median), sigma)
    return max(bounds[0], min(bounds[1], round(value)))


def sample_upto(rng: random.Random, items: tuple[str, ...], count: int) -> list[str]:
    """Rút không lặp tối đa ``count`` phần tử, giữ thứ tự rút.

    Args:
        rng: RNG.
        items: Tập nguồn.
        count: Số phần tử mong muốn.

    Returns:
        Danh sách phần tử (ít hơn ``count`` nếu nguồn không đủ).
    """
    return rng.sample(items, min(count, len(items)))

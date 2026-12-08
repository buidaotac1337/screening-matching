"""Định dạng mốc thời gian trong CV, gồm các kiểu lộn xộn của nhiễu ``date_format_mix``."""

from __future__ import annotations

import random
from typing import Final

MONTH_ABBR: Final = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
STYLES: Final = {
    "vi": ("mm/yyyy", "Tm/yyyy", "mon yyyy", "yyyy-mm"),
    "en": ("mm/yyyy", "mon yyyy", "yyyy-mm"),
}
DEFAULT_STYLE: Final = "mm/yyyy"
PRESENT_VARIANTS: Final = {
    "vi": ("nay", "hiện tại", "Hiện tại"),
    "en": ("Present", "now", "Current"),
}
DASHES: Final = (" – ", " - ", " ~ ")


def format_month(label: str, style: str) -> str:
    """Định dạng một tháng ``YYYY-MM``.

    Args:
        label: Tháng dạng ``YYYY-MM``.
        style: Một trong các kiểu ở ``STYLES``.

    Returns:
        Chuỗi hiển thị (``03/2021``, ``T3/2021``, ``Mar 2021``, ``2021-03``).

    Raises:
        ValueError: Nếu kiểu không hỗ trợ.
    """
    year, month = label[:4], int(label[5:7])
    if style == "mm/yyyy":
        return f"{month:02d}/{year}"
    if style == "Tm/yyyy":
        return f"T{month}/{year}"
    if style == "mon yyyy":
        return f"{MONTH_ABBR[month - 1]} {year}"
    if style == "yyyy-mm":
        return label
    msg = f"kiểu ngày không hỗ trợ: {style}"
    raise ValueError(msg)


def format_range(
    rng: random.Random, span: tuple[str, str | None], lang: str, *, mixed: bool
) -> str:
    """Định dạng khoảng thời gian một công việc.

    Args:
        rng: RNG của hồ sơ.
        span: (tháng bắt đầu, tháng kết thúc hoặc ``None`` nếu đang làm).
        lang: Ngôn ngữ CV.
        mixed: Nếu ``True`` thì mỗi mốc chọn kiểu ngẫu nhiên (nhiễu ``date_format_mix``).

    Returns:
        Chuỗi như ``03/2021 – nay``.
    """
    start, end = span
    styles = STYLES[lang]
    first = rng.choice(styles) if mixed else DEFAULT_STYLE
    second = rng.choice(styles) if mixed else DEFAULT_STYLE
    dash = rng.choice(DASHES) if mixed else DASHES[0]
    if end is None:
        present = rng.choice(PRESENT_VARIANTS[lang]) if mixed else PRESENT_VARIANTS[lang][0]
        return f"{format_month(start, first)}{dash}{present}"
    return f"{format_month(start, first)}{dash}{format_month(end, second)}"

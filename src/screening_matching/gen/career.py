"""Dựng dòng thời gian công việc của một hồ sơ (SPEC §4A).

Số năm kinh nghiệm luôn suy ra từ mốc thời gian công việc, không rút độc lập. Nhờ vậy proxy tuổi
qua số năm kinh nghiệm (SPEC §4K) giống dữ liệu thật: tương quan với tuổi nhưng có trần.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Final

from screening_matching.gen.bank import Catalog
from screening_matching.gen.model import Experience
from screening_matching.gen.settings import SENIORITIES, GeneratorSettings

MONTHS_PER_YEAR: Final = 12
MAX_JOBS: Final = 5
MIN_JOB_MONTHS: Final = 3
MONTHS_PER_EXTRA_JOB: Final = 30
CURRENT_JOB_RATE: Final = 0.65
JOB_SKILL_KEEP: Final = 0.6
MIN_JOB_SKILLS: Final = 2
INTERN_MAX_MONTHS: Final = 6


@dataclass(frozen=True, slots=True)
class CareerRequest:
    """Đầu vào để dựng dòng thời gian.

    Attributes:
        lang: Ngôn ngữ CV.
        family: Nhóm vai trò hiện tại.
        seniority: Cấp bậc hiện tại.
        skills: Kỹ năng thật của hồ sơ (mã chuẩn).
        required: Kỹ năng bắt buộc phải xuất hiện trong công việc hiện tại.
        submitted_month: Tháng nộp CV (số tháng kể từ năm 0).
        switch_family: Nhóm vai trò cũ nếu người này từng chuyển nghề.
    """

    lang: str
    family: str
    seniority: str
    skills: tuple[str, ...]
    required: tuple[str, ...]
    submitted_month: int
    switch_family: str | None


def month_index(year: int, month: int) -> int:
    """Đổi (năm, tháng) sang số tháng kể từ năm 0.

    Args:
        year: Năm.
        month: Tháng 1–12.

    Returns:
        Chỉ số tháng.
    """
    return year * MONTHS_PER_YEAR + month - 1


def month_label(index: int) -> str:
    """Đổi chỉ số tháng sang ``YYYY-MM``.

    Args:
        index: Chỉ số tháng.

    Returns:
        Chuỗi ``YYYY-MM``.
    """
    return f"{index // MONTHS_PER_YEAR:04d}-{index % MONTHS_PER_YEAR + 1:02d}"


def build_career(
    rng: random.Random, settings: GeneratorSettings, catalog: Catalog, request: CareerRequest
) -> tuple[Experience, ...]:
    """Sinh các công việc, mới nhất trước.

    Args:
        rng: RNG của hồ sơ.
        settings: Tham số bộ sinh.
        catalog: Dữ liệu tĩnh.
        request: Đầu vào.

    Returns:
        Các công việc (rỗng nếu chưa có kinh nghiệm).
    """
    low, high = settings.population.years_by_seniority[request.seniority]
    total = round(rng.uniform(low, high) * MONTHS_PER_YEAR)
    if total < MIN_JOB_MONTHS:
        return ()
    durations = _split_months(rng, total)
    cursor = request.submitted_month
    if rng.random() >= CURRENT_JOB_RATE:
        cursor -= rng.randint(1, 6)
    jobs: list[Experience] = []
    level = SENIORITIES.index(request.seniority)
    for position, months in enumerate(durations):
        family = request.family
        if request.switch_family and position == len(durations) - 1 and position > 0:
            family = request.switch_family
        job_level = _job_level(level, position, months)
        skills = _job_skills(rng, catalog, request, family, is_current=position == 0)
        start = cursor - months + 1
        jobs.append(
            Experience(
                family=family,
                seniority=SENIORITIES[job_level],
                title=job_title(catalog, request.lang, family, SENIORITIES[job_level]),
                company=company_name(rng, catalog, request.lang),
                start=month_label(start),
                end=None if cursor == request.submitted_month else month_label(cursor),
                months=months,
                skills=skills,
            )
        )
        cursor = start - 1 - rng.randint(0, 3)
    return tuple(jobs)


def job_title(catalog: Catalog, lang: str, family: str, seniority: str) -> str:
    """Chức danh = tiền tố cấp bậc + tên vai trò.

    Args:
        catalog: Dữ liệu tĩnh.
        lang: Ngôn ngữ.
        family: Nhóm vai trò.
        seniority: Cấp bậc.

    Returns:
        Chức danh hiển thị.
    """
    prefix = catalog.bank.label(f"seniority_prefix.{seniority}_{lang}")
    title = catalog.roles[family].titles[lang]
    return f"{prefix} {title}".strip()


def company_name(rng: random.Random, catalog: Catalog, lang: str) -> str:
    """Tên công ty hư cấu.

    Args:
        rng: RNG.
        catalog: Dữ liệu tĩnh.
        lang: Ngôn ngữ.

    Returns:
        Tên công ty.
    """
    core = rng.choice(catalog.bank.items("orgs.company_core"))
    suffix = rng.choice(catalog.bank.items("orgs.company_suffix"))
    if lang == "vi":
        prefix = rng.choice(catalog.bank.items("orgs.company_prefix_vi"))
        return f"{prefix} {core} {suffix}"
    return f"{core} {suffix} JSC"


def _split_months(rng: random.Random, total: int) -> list[int]:
    """Chia tổng số tháng cho 1–5 công việc, mỗi việc ít nhất ``MIN_JOB_MONTHS`` tháng."""
    jobs = 1 + total // MONTHS_PER_EXTRA_JOB + rng.randint(-1, 1)
    jobs = max(1, min(MAX_JOBS, jobs, total // MIN_JOB_MONTHS))
    weights = [rng.uniform(0.5, 1.5) for _ in range(jobs)]
    spare = total - jobs * MIN_JOB_MONTHS
    shares = [MIN_JOB_MONTHS + int(spare * weight / sum(weights)) for weight in weights]
    shares[0] += total - sum(shares)
    return shares


def _job_level(current: int, position: int, months: int) -> int:
    """Cấp bậc của công việc thứ ``position`` (0 là hiện tại): lùi dần về quá khứ."""
    level = max(1, current - position) if current > 0 else 0
    if level == 0 and months > INTERN_MAX_MONTHS:
        return 1
    return level


def _job_skills(
    rng: random.Random, catalog: Catalog, request: CareerRequest, family: str, *, is_current: bool
) -> tuple[str, ...]:
    """Kỹ năng dùng trong một công việc."""
    if family != request.family:
        return tuple(catalog.roles[family].core[:3])
    picked = [skill for skill in request.skills if rng.random() < JOB_SKILL_KEEP]
    for skill in request.skills:
        if len(picked) >= MIN_JOB_SKILLS:
            break
        if skill not in picked:
            picked.append(skill)
    if is_current:
        picked.extend(skill for skill in request.required if skill not in picked)
    order = {skill: index for index, skill in enumerate(request.skills)}
    return tuple(sorted(picked, key=lambda skill: order.get(skill, len(order))))

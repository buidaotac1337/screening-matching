"""Sinh JD có cấu trúc và hard negative có chủ đích cho từng JD đang mở (SPEC §4A)."""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final

from screening_matching.gen.bank import Catalog
from screening_matching.gen.career import job_title
from screening_matching.gen.model import JobRequirement
from screening_matching.gen.profiles import REMOTE, ProfileRequest, ProfileSpec
from screening_matching.gen.rng import entity_rng, sample_upto, weighted_choice
from screening_matching.gen.settings import SENIORITIES, GeneratorSettings

HARD_NEGATIVE_KINDS: Final = ("missing_must", "wrong_seniority", "wish_to_learn")
CLOSED_MAX_AGE_DAYS: Final = 5 * 365
# Cấp bậc lệch ít nhất 2 bậc: đủ kỹ năng nhưng sai cấp bậc rõ ràng.
SENIORITY_GAP: Final = 2


@dataclass(frozen=True, slots=True)
class HardNegative:
    """Một hồ sơ hard negative cần sinh.

    Attributes:
        jd_id: JD mà hồ sơ nhắm tới.
        kind: Loại hard negative.
        request: Yêu cầu sinh hồ sơ.
    """

    jd_id: str
    kind: str
    request: ProfileRequest


def jd_id(index: int) -> str:
    """Mã JD theo chỉ số (đang mở trước, đã đóng sau).

    Args:
        index: Chỉ số từ 0.

    Returns:
        Mã ``jd-0001``...
    """
    return f"jd-{index + 1:04d}"


def generate_jd(settings: GeneratorSettings, catalog: Catalog, index: int) -> JobRequirement:
    """Sinh JD thứ ``index``; ``open_jds`` JD đầu tiên đang mở.

    Args:
        settings: Tham số bộ sinh.
        catalog: Dữ liệu tĩnh.
        index: Chỉ số JD.

    Returns:
        Yêu cầu JD.
    """
    rng = entity_rng(settings.seed, "jd", index)
    jd = settings.jd
    family = weighted_choice(rng, {k: role.weight for k, role in catalog.roles.items()})
    seniority = weighted_choice(rng, jd.seniority_weights)
    lang = "vi" if rng.random() < settings.population.vi_fraction else "en"
    must = _must_have(rng, settings, catalog, family)
    pool = tuple(skill for skill in catalog.roles[family].optional if skill not in must)
    nice = sample_upto(rng, pool, rng.randint(jd.nice_min, jd.nice_max))
    locations = {k: v for k, v in settings.population.location_weights.items() if k != REMOTE}
    is_open = index < settings.scale.open_jds
    return JobRequirement(
        jd_id=jd_id(index),
        lang=lang,
        family=family,
        title=job_title(catalog, lang, family, seniority),
        seniority=seniority,
        must_have=must,
        nice_to_have=tuple(nice),
        min_years=jd.min_years[seniority],
        location=weighted_choice(rng, locations),
        remote_ok=rng.random() < jd.remote_ok_rate,
        cap=rng.randint(jd.cap_min, jd.cap_max),
        status="open" if is_open else "closed",
        posted_at=_posted_at(rng, settings, is_open=is_open),
    )


def hard_negatives(settings: GeneratorSettings, job: JobRequirement) -> list[HardNegative]:
    """Các hard negative có chủ đích cho một JD đang mở.

    - ``missing_must``: đúng vai trò, cấp bậc, địa điểm nhưng thiếu một must-have.
    - ``wrong_seniority``: đủ kỹ năng nhưng lệch ít nhất 2 cấp bậc.
    - ``wish_to_learn``: một must-have chỉ nằm ở mục "đang tìm hiểu".

    Args:
        settings: Tham số bộ sinh.
        job: JD đang mở.

    Returns:
        Danh sách hard negative (``hard_negatives_per_kind`` cho mỗi loại).
    """
    items: list[HardNegative] = []
    for kind in HARD_NEGATIVE_KINDS:
        for copy in range(settings.scale.hard_negatives_per_kind):
            rng = entity_rng(settings.seed, f"hn-{kind}", f"{job.jd_id}-{copy}")
            spec = _hard_negative_spec(rng, job, kind)
            cv_id = f"cv-h-{job.jd_id[3:]}-{kind[:4]}-{copy}"
            items.append(HardNegative(job.jd_id, kind, ProfileRequest(cv_id, "s", spec)))
    return items


def _hard_negative_spec(rng: random.Random, job: JobRequirement, kind: str) -> ProfileSpec:
    """Ràng buộc hồ sơ cho từng loại hard negative."""
    full = (*job.must_have, *job.nice_to_have)
    if kind == "wrong_seniority":
        seniority = _far_seniority(rng, job.seniority)
        return ProfileSpec(job.family, seniority, job.location, require=full)
    dropped = rng.choice(job.must_have)
    keep = tuple(skill for skill in full if skill != dropped)
    if kind == "missing_must":
        return ProfileSpec(job.family, job.seniority, job.location, keep, exclude=(dropped,))
    return ProfileSpec(job.family, job.seniority, job.location, keep, wish=(dropped,))


def _far_seniority(rng: random.Random, seniority: str) -> str:
    """Một cấp bậc cách cấp bậc của JD ít nhất ``SENIORITY_GAP`` bậc."""
    level = SENIORITIES.index(seniority)
    far = [name for i, name in enumerate(SENIORITIES) if abs(i - level) >= SENIORITY_GAP]
    return rng.choice(far)


def _must_have(
    rng: random.Random, settings: GeneratorSettings, catalog: Catalog, family: str
) -> tuple[str, ...]:
    """Must-have: kỹ năng lõi trước, rồi một nhóm ``any_of`` hoặc kỹ năng tùy chọn."""
    role = catalog.roles[family]
    count = rng.randint(settings.jd.must_min, settings.jd.must_max)
    picked = sample_upto(rng, role.core, count)
    if role.any_of:
        picked.extend(rng.choice(role.any_of))
    if len(picked) < count:
        extra = tuple(skill for skill in role.optional if skill not in picked)
        picked.extend(sample_upto(rng, extra, count - len(picked)))
    return tuple(dict.fromkeys(picked))


def _posted_at(rng: random.Random, settings: GeneratorSettings, *, is_open: bool) -> str:
    """Ngày đăng: JD đang mở trong vài tuần gần đây, JD đã đóng trong vài năm trước."""
    end = datetime(settings.as_of.year, settings.as_of.month, settings.as_of.day, tzinfo=UTC)
    window = settings.jd.open_posted_within_days
    days = rng.randint(0, window) if is_open else rng.randint(window + 1, CLOSED_MAX_AGE_DAYS)
    return (end - timedelta(days=days)).isoformat().replace("+00:00", "Z")

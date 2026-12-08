"""Sinh hồ sơ ứng viên có cấu trúc, tức ground truth (SPEC §4A)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

from screening_matching.gen.bank import Catalog
from screening_matching.gen.career import CareerRequest, build_career, month_index
from screening_matching.gen.model import CandidateProfile, Education, Experience, Identity
from screening_matching.gen.rng import sample_upto, weighted_choice
from screening_matching.gen.settings import SENIORITIES, GeneratorSettings
from screening_matching.text.vietnamese import ascii_slug

REMOTE: Final = "Remote"
GRADUATION_AGE: Final = 22
DAYS_PER_MONTH: Final = 30.44
MASTER_RATE: Final = 0.08
EXPERIENCED_LEVEL: Final = SENIORITIES.index("middle")


@dataclass(frozen=True, slots=True)
class ProfileSpec:
    """Ràng buộc khi sinh một hồ sơ; trường để trống thì rút ngẫu nhiên.

    Dùng để dựng hard negative có chủ đích cho một JD (SPEC §4A).

    Attributes:
        family: Ép nhóm vai trò.
        seniority: Ép cấp bậc.
        location: Ép nơi làm việc mong muốn.
        require: Kỹ năng phải có.
        exclude: Kỹ năng không được có.
        wish: Kỹ năng chỉ nằm ở mục "đang tìm hiểu".
    """

    family: str | None = None
    seniority: str | None = None
    location: str | None = None
    require: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    wish: tuple[str, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class ProfileRequest:
    """Định danh hồ sơ cần sinh.

    Attributes:
        cv_id: Mã CV.
        layer: ``s`` hoặc ``t``.
        spec: Ràng buộc.
    """

    cv_id: str
    layer: str
    spec: ProfileSpec = field(default_factory=ProfileSpec)


def generate_profile(
    rng: random.Random, settings: GeneratorSettings, catalog: Catalog, request: ProfileRequest
) -> CandidateProfile:
    """Sinh một hồ sơ ứng viên.

    Args:
        rng: RNG riêng của hồ sơ.
        settings: Tham số bộ sinh.
        catalog: Dữ liệu tĩnh.
        request: Mã, lớp và ràng buộc.

    Returns:
        Hồ sơ đầy đủ.
    """
    spec = request.spec
    population = settings.population
    lang = "vi" if rng.random() < population.vi_fraction else "en"
    family = spec.family or weighted_choice(rng, _family_weights(catalog))
    seniority = spec.seniority or weighted_choice(rng, population.seniority_weights)
    location = spec.location or weighted_choice(rng, population.location_weights)
    submitted = _submitted_at(rng, settings)
    skills = _pick_skills(rng, settings, catalog, family, spec)
    # Hard negative không được chuyển nghề: kỹ năng của nghề cũ có thể làm lộ lại kỹ năng bị loại.
    constrained = bool(spec.exclude or spec.wish)
    switch = None if constrained else _switch_family(rng, settings, catalog, family)
    career = build_career(
        rng,
        settings,
        catalog,
        CareerRequest(
            lang=lang,
            family=family,
            seniority=seniority,
            skills=skills,
            required=spec.require,
            submitted_month=month_index(submitted.year, submitted.month),
            switch_family=switch,
        ),
    )
    all_skills = _union(skills, *(job.skills for job in career))
    grad_year = _graduation_year(rng, career, submitted.year, seniority)
    return CandidateProfile(
        cv_id=request.cv_id,
        layer=request.layer,
        lang=lang,
        family=family,
        seniority=seniority,
        location=location,
        submitted_at=submitted.isoformat().replace("+00:00", "Z"),
        identity=_identity(rng, catalog, grad_year, location),
        experiences=career,
        education=_education(rng, settings, catalog, lang, grad_year, seniority),
        skills=all_skills,
        wish_to_learn=_wish(rng, settings, catalog, family, all_skills, spec.wish),
        languages=tuple(
            sample_upto(rng, catalog.bank.items(f"languages.{lang}"), rng.randint(1, 2))
        ),
        total_experience_years=round(sum(job.months for job in career) / 12, 1),
    )


def _family_weights(catalog: Catalog) -> dict[str, float]:
    """Trọng số nhóm vai trò."""
    return {family_id: role.weight for family_id, role in catalog.roles.items()}


def _submitted_at(rng: random.Random, settings: GeneratorSettings) -> datetime:
    """Thời điểm nộp: một phần nằm trong cửa sổ gần đây, phần còn lại trải từ năm lưu trữ đầu."""
    end = datetime(settings.as_of.year, settings.as_of.month, settings.as_of.day, tzinfo=UTC)
    population = settings.population
    window_start = end - timedelta(days=population.recent_months * DAYS_PER_MONTH)
    if rng.random() < population.recent_fraction:
        low, high = window_start, end
    else:
        low, high = datetime(population.archive_start_year, 1, 1, tzinfo=UTC), window_start
    seconds = int((high - low).total_seconds())
    return low + timedelta(seconds=rng.randrange(seconds))


def _pick_skills(
    rng: random.Random,
    settings: GeneratorSettings,
    catalog: Catalog,
    family: str,
    spec: ProfileSpec,
) -> tuple[str, ...]:
    """Kỹ năng của nhóm vai trò, cộng/trừ theo ràng buộc."""
    role = catalog.roles[family]
    population = settings.population
    picked = [skill for skill in role.core if rng.random() < population.core_skill_keep]
    if role.any_of:
        picked.extend(rng.choice(role.any_of))
    count = rng.randint(population.optional_skills_min, population.optional_skills_max)
    picked.extend(sample_upto(rng, role.optional, count))
    picked.extend(spec.require)
    banned = set(spec.exclude) | set(spec.wish)
    return tuple(skill for skill in _union(tuple(picked)) if skill not in banned)


def _switch_family(
    rng: random.Random, settings: GeneratorSettings, catalog: Catalog, family: str
) -> str | None:
    """Nhóm vai trò cũ nếu hồ sơ này từng chuyển nghề."""
    if rng.random() >= settings.population.career_switch_rate:
        return None
    others = tuple(family_id for family_id in catalog.roles if family_id != family)
    return rng.choice(others)


def _graduation_year(
    rng: random.Random, career: tuple[Experience, ...], submitted_year: int, seniority: str
) -> int:
    """Năm tốt nghiệp: trước công việc đầu tiên; thực tập sinh thì sắp tốt nghiệp."""
    if seniority == "intern" or not career:
        return submitted_year + rng.randint(0, 1)
    first_start = int(career[-1].start[:4])
    return first_start - rng.randint(0, 1)


def _identity(rng: random.Random, catalog: Catalog, grad_year: int, location: str) -> Identity:
    """Danh tính tổng hợp: tên ghép ngẫu nhiên, email ở tên miền ví dụ."""
    bank = catalog.bank
    gender = rng.choice(("male", "female"))
    surname = rng.choice(bank.items("names.surnames"))
    middle = rng.choice(bank.items(f"names.middle_{gender}"))
    given = rng.choice(bank.items(f"names.given_{gender}"))
    birth_year = grad_year - GRADUATION_AGE - rng.randint(0, 2)
    city = location if location != REMOTE else rng.choice(("Hà Nội", "TP. Hồ Chí Minh"))
    email = (
        f"{ascii_slug(given)}.{ascii_slug(surname)}{birth_year % 100:02d}{rng.randint(0, 999):03d}"
    )
    return Identity(
        full_name=f"{surname} {middle} {given}",
        gender=gender,
        birth_year=birth_year,
        email=f"{email}@example.com",
        phone=f"09{rng.randint(0, 99_999_999):08d}",
        address=f"{rng.choice(bank.items('orgs.districts'))}, {city}",
    )


def _education(
    rng: random.Random,
    settings: GeneratorSettings,
    catalog: Catalog,
    lang: str,
    grad_year: int,
    seniority: str,
) -> tuple[Education, ...]:
    """Bằng chính, có thể thêm bằng thạc sĩ với người từ middle trở lên."""
    bank = catalog.bank
    field_name = rng.choice(bank.items(f"education.field_{lang}"))
    degree = weighted_choice(rng, settings.population.degree_weights)
    items = [Education(degree, field_name, _school(rng, catalog, lang), grad_year)]
    if SENIORITIES.index(seniority) >= EXPERIENCED_LEVEL and rng.random() < MASTER_RATE:
        master_year = grad_year + rng.randint(2, 4)
        items.insert(0, Education("master", field_name, _school(rng, catalog, lang), master_year))
    return tuple(items)


def _school(rng: random.Random, catalog: Catalog, lang: str) -> str:
    """Tên trường hư cấu."""
    kind = rng.choice(catalog.bank.items(f"orgs.school_kind_{lang}"))
    place = rng.choice(catalog.bank.items("orgs.school_place"))
    return f"{kind} {place}" if lang == "vi" else f"{place} {kind}"


def _wish(
    rng: random.Random,
    settings: GeneratorSettings,
    catalog: Catalog,
    family: str,
    skills: tuple[str, ...],
    forced: tuple[str, ...],
) -> tuple[str, ...]:
    """Kỹ năng chỉ ghi ở mục "đang tìm hiểu", không trùng kỹ năng thật."""
    owned = set(skills)
    pool = tuple(skill for skill in catalog.roles[family].optional if skill not in owned)
    count = rng.randint(0, settings.population.wish_to_learn_max)
    wishes = _union(forced, tuple(sample_upto(rng, pool, count)))
    return tuple(skill for skill in wishes if skill not in owned)


def _union(*groups: tuple[str, ...]) -> tuple[str, ...]:
    """Hợp các nhóm, giữ thứ tự xuất hiện đầu tiên."""
    return tuple(dict.fromkeys(skill for group in groups for skill in group))

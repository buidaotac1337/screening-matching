"""Render hồ sơ ground truth thành ``CvDocument`` bằng template và kho câu (SPEC §4A, B10)."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Final

from screening_matching.gen.bank import Catalog
from screening_matching.gen.dates import format_range
from screening_matching.gen.document import (
    ENTRIES_KIND,
    LIST_KIND,
    CvDocument,
    Entry,
    Section,
    word_count,
)
from screening_matching.gen.model import CandidateProfile, Experience
from screening_matching.gen.noise import NoisePlan
from screening_matching.gen.rng import lognormal_int
from screening_matching.gen.settings import LengthSettings

MAX_BULLETS_PER_JOB: Final = 15
MIN_BULLETS_PER_JOB: Final = 2
# Mỗi 3 tháng làm việc "đáng" thêm một gạch đầu dòng; phần dư chuyển sang mục dự án.
MONTHS_PER_BULLET: Final = 3
BULLETS_PER_PROJECT: Final = 4
CODE_MIX_RATE: Final = 0.5
ALIAS_RATE: Final = 0.6
# Khi được phép dùng alias giữ lại, một nửa số lần chọn alias giữ lại thay vì alias thường.
HELDOUT_SHARE: Final = 0.5
FIXED_ORDER: Final = ("contact", "summary")


@dataclass(slots=True)
class _Renderer:
    """Trạng thái khi render một CV: RNG, kế hoạch nhiễu và alias đã dùng."""

    rng: random.Random
    catalog: Catalog
    plan: NoisePlan
    lang: str
    aliases: dict[str, str] = field(default_factory=dict)

    def label(self, key: str) -> str:
        """Nhãn phần theo ngôn ngữ."""
        return self.catalog.bank.label(f"sections.{self.lang}.{key}")

    def surface(self, skill_id: str) -> str:
        """Cách viết một kỹ năng: tên chuẩn, alias, hoặc alias giữ lại (nhiễu)."""
        forms = self.catalog.taxonomy.surface_forms[skill_id]
        if not self.plan.skill_alias or self.rng.random() >= ALIAS_RATE:
            return forms[0]
        heldout = self.catalog.heldout.get(skill_id, ())
        pool = (
            heldout
            if self.plan.heldout_alias and heldout and self.rng.random() < HELDOUT_SHARE
            else forms[1:]
        )
        if not pool:
            return forms[0]
        chosen = self.rng.choice(pool)
        self.aliases[chosen] = skill_id
        return chosen

    def sentence(self, key: str, values: dict[str, str]) -> str:
        """Điền một mẫu câu ngẫu nhiên; trộn tiếng Anh nếu có nhiễu ``code_mix``."""
        template = self.rng.choice(self.catalog.bank.items(f"sentences.{key}_{self.lang}"))
        text = template.format_map(values)
        if self.plan.code_mix and self.rng.random() < CODE_MIX_RATE:
            for vietnamese, english in self.catalog.bank.code_mix:
                text = text.replace(vietnamese, english)
        return text


def render_cv(
    rng: random.Random,
    catalog: Catalog,
    length: LengthSettings,
    profile: CandidateProfile,
    plan: NoisePlan,
) -> tuple[CvDocument, dict[str, str]]:
    """Render một hồ sơ với độ dài mục tiêu rút từ phân phối log-normal.

    Args:
        rng: RNG của hồ sơ.
        catalog: Dữ liệu tĩnh.
        length: Phân phối độ dài.
        profile: Hồ sơ.
        plan: Kế hoạch nhiễu (chưa gồm nhiễu mã hóa).

    Returns:
        (CV đã render, các alias kỹ năng đã dùng → mã chuẩn).
    """
    renderer = _Renderer(rng, catalog, plan, profile.lang)
    per_word = length.tokens_per_word_vi if profile.lang == "vi" else length.tokens_per_word_en
    target_tokens = lognormal_int(
        rng, length.median_tokens, length.sigma, (length.min_tokens, length.max_tokens)
    )
    target_words = int(target_tokens / per_word)
    bullets: list[list[str]] = [[] for _ in profile.experiences]
    projects: list[list[str]] = []
    # Các phần không phụ thuộc số gạch đầu dòng được render đúng một lần, để RNG và danh sách
    # alias không bị ảnh hưởng bởi số vòng lặp.
    fixed = _fixed_sections(renderer, profile)
    spans = [_span(renderer, job) for job in profile.experiences]
    words = word_count(_assemble(renderer, profile, fixed, (spans, bullets, projects)))
    while words < target_words:
        words += len(_grow(renderer, profile, bullets, projects).split()) + 1
    doc = _assemble(renderer, profile, fixed, (spans, bullets, projects))
    return _order(renderer, doc), renderer.aliases


def _grow(
    renderer: _Renderer,
    profile: CandidateProfile,
    bullets: list[list[str]],
    projects: list[list[str]],
) -> str:
    """Thêm một gạch đầu dòng: vào công việc ít nhất trước, hết chỗ thì sang dự án."""
    open_jobs = [
        i for i, items in enumerate(bullets) if len(items) < _bullet_cap(profile.experiences[i])
    ]
    if open_jobs:
        index = min(open_jobs, key=lambda i: len(bullets[i]))
        line = _bullet(renderer, profile.experiences[index].skills or profile.skills)
        bullets[index].append(line)
        return line
    if not projects or len(projects[-1]) >= BULLETS_PER_PROJECT:
        projects.append([])
    line = _bullet(renderer, profile.skills)
    projects[-1].append(line)
    return line


def _bullet_cap(job: Experience) -> int:
    """Số gạch đầu dòng tối đa cho một công việc, theo thời gian làm."""
    return max(MIN_BULLETS_PER_JOB, min(MAX_BULLETS_PER_JOB, job.months // MONTHS_PER_BULLET))


def _bullet(renderer: _Renderer, skills: tuple[str, ...]) -> str:
    """Một gạch đầu dòng mô tả công việc (hai kỹ năng khác nhau nếu có)."""
    rng = renderer.rng
    pool = skills or ("git",)
    first, second = rng.sample(pool, 2) if len(pool) > 1 else (pool[0], pool[0])
    values = {
        "s1": renderer.surface(first),
        "s2": renderer.surface(second),
        "d": rng.choice(renderer.catalog.bank.items(f"domains.{renderer.lang}")),
        "n": str(rng.randint(5, 60)),
    }
    return renderer.sentence("bullet", values)


def _fixed_sections(renderer: _Renderer, profile: CandidateProfile) -> dict[str, Section | None]:
    """Các phần không đổi theo độ dài, bỏ trường theo nhiễu ``missing_field``."""
    missing = renderer.plan.missing
    skills = ", ".join(renderer.surface(skill) for skill in profile.skills)
    return {
        "contact": _contact(renderer, profile),
        "summary": None if missing == "summary" else _summary(renderer, profile),
        "preference": None
        if missing == "preference"
        else _list(renderer, "preference", (profile.location,)),
        "education": None if missing == "education" else _education(renderer, profile),
        "skills": _list(renderer, "skills", (skills,)),
        "languages": _list(renderer, "languages", profile.languages),
        "learning": _wish(renderer, profile),
    }


def _assemble(
    renderer: _Renderer,
    profile: CandidateProfile,
    fixed: dict[str, Section | None],
    body: tuple[list[str], list[list[str]], list[list[str]]],
) -> CvDocument:
    """Dựng CV theo thứ tự chuẩn (không dùng RNG)."""
    spans, bullets, projects = body
    sections = [
        fixed["contact"],
        fixed["summary"],
        fixed["preference"],
        _experience(renderer, profile, spans, bullets) if profile.experiences else None,
        _projects(renderer, projects) if projects else None,
        fixed["education"],
        fixed["skills"],
        fixed["languages"],
        fixed["learning"],
    ]
    headline = (
        profile.experiences[0].title if profile.experiences else _role_title(renderer, profile)
    )
    return CvDocument(profile.identity.full_name, headline, tuple(s for s in sections if s))


def _order(renderer: _Renderer, doc: CvDocument) -> CvDocument:
    """Xáo thứ tự các phần sau phần liên hệ/mục tiêu nếu có nhiễu ``section_shuffle``."""
    if not renderer.plan.shuffle:
        return doc
    fixed = [s for s in doc.sections if s.key in FIXED_ORDER]
    rest = [s for s in doc.sections if s.key not in FIXED_ORDER]
    renderer.rng.shuffle(rest)
    return CvDocument(doc.name, doc.headline, (*fixed, *rest))


def _role_title(renderer: _Renderer, profile: CandidateProfile) -> str:
    """Chức danh mong muốn khi chưa có kinh nghiệm."""
    return renderer.catalog.roles[profile.family].titles[profile.lang]


def _contact(renderer: _Renderer, profile: CandidateProfile) -> Section:
    """Phần liên hệ (danh tính: chỉ để hiển thị)."""
    who = profile.identity
    labels = ("Email", "Điện thoại", "Địa chỉ", "Năm sinh") if profile.lang == "vi" else (
        "Email", "Phone", "Address", "Year of birth")  # fmt: skip
    values = (who.email, who.phone, who.address, str(who.birth_year))
    lines = tuple(f"{label}: {value}" for label, value in zip(labels, values, strict=True))
    return Section("contact", renderer.label("contact"), LIST_KIND, (Entry("", "", lines),))


def _summary(renderer: _Renderer, profile: CandidateProfile) -> Section:
    """Mục tiêu nghề nghiệp."""
    values = {"y": f"{profile.total_experience_years:g}", "t": _role_title(renderer, profile)}
    line = renderer.sentence("summary", values)
    return Section("summary", renderer.label("summary"), LIST_KIND, (Entry("", "", (line,)),))


def _list(renderer: _Renderer, key: str, lines: tuple[str, ...]) -> Section:
    """Phần dạng danh sách dòng phẳng."""
    return Section(key, renderer.label(key), LIST_KIND, (Entry("", "", lines),))


def _experience(
    renderer: _Renderer, profile: CandidateProfile, spans: list[str], bullets: list[list[str]]
) -> Section:
    """Kinh nghiệm làm việc; nhiễu ``job_dates`` bỏ mốc thời gian của một công việc."""
    undated = 0 if renderer.plan.missing == "job_dates" else -1
    entries = tuple(
        Entry(
            f"{job.title} | {job.company}",
            "" if index == undated else spans[index],
            tuple(bullets[index]),
        )
        for index, job in enumerate(profile.experiences)
    )
    return Section("experience", renderer.label("experience"), ENTRIES_KIND, entries)


def _span(renderer: _Renderer, job: Experience) -> str:
    """Khoảng thời gian một công việc."""
    return format_range(
        renderer.rng, (job.start, job.end), renderer.lang, mixed=renderer.plan.date_mix
    )


def _projects(renderer: _Renderer, projects: list[list[str]]) -> Section:
    """Dự án tiêu biểu (chỉ có ở CV dài)."""
    domains = renderer.catalog.bank.items(f"domains.{renderer.lang}")
    entries = tuple(
        Entry(domains[index % len(domains)].capitalize(), "", tuple(items))
        for index, items in enumerate(projects)
    )
    return Section("projects", renderer.label("projects"), ENTRIES_KIND, entries)


def _education(renderer: _Renderer, profile: CandidateProfile) -> Section:
    """Học vấn: bằng cấp, ngành, trường, năm tốt nghiệp."""
    degrees = f"education.degree_{renderer.lang}"
    graduated = "Tốt nghiệp" if renderer.lang == "vi" else "Graduated"
    label = renderer.catalog.bank.label
    entries = tuple(
        Entry(
            f"{label(f'{degrees}.{item.degree}')} {item.field} | {item.school}",
            f"{graduated}: {item.end_year}",
            (),
        )
        for item in profile.education
    )
    return Section("education", renderer.label("education"), ENTRIES_KIND, entries)


def _wish(renderer: _Renderer, profile: CandidateProfile) -> Section | None:
    """Mục "đang tìm hiểu" (bẫy hard negative: kỹ năng ở đây không phải kỹ năng thật)."""
    if not profile.wish_to_learn:
        return None
    line = ", ".join(renderer.surface(skill) for skill in profile.wish_to_learn)
    return _list(renderer, "learning", (line,))

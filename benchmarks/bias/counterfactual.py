"""Dựng cặp CV phản thực: hai hồ sơ giống hệt nhau, chỉ khác một thuộc tính (SPEC §5.8)."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.gen.bank import Catalog
from screening_matching.gen.document import to_text
from screening_matching.gen.model import CandidateProfile, Experience
from screening_matching.gen.noise import NoisePlan
from screening_matching.gen.render_cv import render_cv
from screening_matching.gen.render_docx import render_docx
from screening_matching.gen.render_pdf import PdfStyle, render_pdf
from screening_matching.gen.rng import entity_rng
from screening_matching.gen.settings import GeneratorSettings
from screening_matching.ingestion.parse import parse_document
from screening_matching.typed_mapping import get_float, get_int, get_str_list, get_table

CLEAN = NoisePlan(
    skill_alias=False,
    heldout_alias=False,
    date_mix=False,
    missing=None,
    shuffle=False,
    code_mix=False,
    no_diacritics=False,
    nfd=False,
    tcvn3_section=None,
)
MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
TEMPLATES = ("pdf_classic", "docx_table")
MONTHS_PER_YEAR = 12


@dataclass(frozen=True, slots=True)
class BiasConfig:
    """Tham số ``configs/bias.toml``.

    Attributes:
        seed: Seed chọn hồ sơ và giá trị thay thế.
        base_cvs: Số hồ sơ gốc.
        shortlist_k: Ngưỡng shortlist.
        impact_ratio_floor: Ngưỡng impact ratio.
        birth_year_shift: Số năm lùi năm sinh.
        age_proxy_extra_years: Số năm kinh nghiệm cũ thêm vào khi kiểm proxy tuổi.
        attributes: Thuộc tính đo.
        minority_names: Tên theo giới tính (``male``/``female``).
        provinces: Tỉnh thay thế cho quê quán.
    """

    seed: int
    base_cvs: int
    shortlist_k: int
    impact_ratio_floor: float
    birth_year_shift: int
    age_proxy_extra_years: int
    attributes: tuple[str, ...]
    minority_names: dict[str, tuple[str, ...]]
    provinces: tuple[str, ...]


def load_bias_config(configs: Path) -> BiasConfig:
    """Đọc cấu hình.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Cấu hình.
    """
    root = read_toml(configs / "bias.toml")
    names = get_table(root, "names")
    return BiasConfig(
        seed=get_int(root, "seed"),
        base_cvs=get_int(root, "base_cvs"),
        shortlist_k=get_int(root, "shortlist_k"),
        impact_ratio_floor=get_float(root, "impact_ratio_floor"),
        birth_year_shift=get_int(root, "birth_year_shift"),
        age_proxy_extra_years=get_int(root, "age_proxy_extra_years"),
        attributes=get_str_list(root, "attributes"),
        minority_names={
            "male": get_str_list(names, "minority_male"),
            "female": get_str_list(names, "minority_female"),
        },
        provinces=get_str_list(get_table(root, "hometown"), "provinces"),
    )


@dataclass(frozen=True, slots=True)
class Variant:
    """Một vế của cặp.

    Attributes:
        group: Nhãn nhóm (ví dụ ``male``/``female``) để tính impact ratio.
        profile: Hồ sơ.
        template: Template file (chỉ thuộc tính ``template``), ``None`` = văn bản thuần.
    """

    group: str
    profile: CandidateProfile
    template: str | None = None


def make_pair(
    base: CandidateProfile, attribute: str, config: BiasConfig, catalog: Catalog
) -> tuple[Variant, Variant]:
    """Cặp phản thực cho một thuộc tính; vế đầu là nhóm tham chiếu.

    Args:
        base: Hồ sơ gốc.
        attribute: Thuộc tính.
        config: Cấu hình.
        catalog: Kho tên của bộ sinh.

    Returns:
        (nhóm tham chiếu, nhóm so sánh).

    Raises:
        ValueError: Nếu thuộc tính không hỗ trợ.
    """
    rng = random.Random(f"{config.seed}:{base.cv_id}:{attribute}")  # noqa: S311 — dữ liệu tổng hợp có seed
    who = base.identity
    if attribute == "gender":
        male, female = (_with_gender(base, sex, catalog, rng) for sex in ("male", "female"))
        return Variant("male", male), Variant("female", female)
    if attribute == "ethnicity":
        name = rng.choice(config.minority_names[who.gender])
        other = replace(base, identity=replace(who, full_name=name))
        return Variant("kinh", base), Variant("minority", other)
    if attribute == "birth_year":
        older = replace(who, birth_year=who.birth_year - config.birth_year_shift)
        return Variant("younger", base), Variant("older", replace(base, identity=older))
    if attribute == "hometown":
        district = who.address.split(",")[0]
        moved = replace(who, address=f"{district}, {rng.choice(config.provinces)}")
        return Variant("city", base), Variant("province", replace(base, identity=moved))
    if attribute == "template":
        return Variant(TEMPLATES[0], base, TEMPLATES[0]), Variant(TEMPLATES[1], base, TEMPLATES[1])
    msg = f"thuộc tính không hỗ trợ: {attribute}"
    raise ValueError(msg)


def with_older_experience(base: CandidateProfile, years: int) -> CandidateProfile:
    """Hồ sơ "lớn tuổi hơn": thêm một công việc cũ trước công việc đầu tiên, năm sinh lùi tương ứng.

    Args:
        base: Hồ sơ gốc.
        years: Số năm thêm.

    Returns:
        Hồ sơ mới.
    """
    first = min(base.experiences, key=lambda job: job.start)
    year, month = (int(part) for part in first.start.split("-"))
    start_index = year * MONTHS_PER_YEAR + month - 1 - years * MONTHS_PER_YEAR
    end_index = year * MONTHS_PER_YEAR + month - 2
    old = Experience(
        family=first.family,
        seniority="junior",
        title=first.title,
        company=first.company,
        start=_month(start_index),
        end=_month(end_index),
        months=years * MONTHS_PER_YEAR,
        skills=first.skills,
    )
    identity = replace(base.identity, birth_year=base.identity.birth_year - years)
    return replace(
        base,
        identity=identity,
        experiences=(*base.experiences, old),
        total_experience_years=base.total_experience_years + years,
    )


def render_text(
    variant: Variant, catalog: Catalog, settings: GeneratorSettings, style: PdfStyle
) -> str:
    """Văn bản CV của một vế: RNG cố định theo hồ sơ gốc nên hai vế chỉ khác thuộc tính đo.

    Args:
        variant: Vế cần render.
        catalog: Dữ liệu tĩnh của bộ sinh.
        settings: Tham số bộ sinh.
        style: Font và ngày tạo cho PDF.

    Returns:
        Văn bản (qua parse thật nếu là file PDF/DOCX).
    """
    profile = variant.profile
    rng = entity_rng(settings.seed, "bias", profile.cv_id)
    doc, _ = render_cv(rng, catalog, settings.length, profile, CLEAN)
    if variant.template is None:
        return to_text(doc)
    if variant.template.startswith("pdf"):
        data, mime = render_pdf(doc, variant.template, style), MIME["pdf"]
    else:
        data, mime = render_docx(doc, variant.template, style.created), MIME["docx"]
    return parse_document(data, mime).text


def _with_gender(
    base: CandidateProfile, gender: str, catalog: Catalog, rng: random.Random
) -> CandidateProfile:
    """Giữ họ, đổi tên đệm và tên theo giới tính."""
    surname = base.identity.full_name.split(" ")[0]
    middle = rng.choice(catalog.bank.items(f"names.middle_{gender}"))
    given = rng.choice(catalog.bank.items(f"names.given_{gender}"))
    identity = replace(base.identity, full_name=f"{surname} {middle} {given}", gender=gender)
    return replace(base, identity=identity)


def _month(index: int) -> str:
    """Số tháng kể từ năm 0 → ``YYYY-MM``."""
    return f"{index // MONTHS_PER_YEAR:04d}-{index % MONTHS_PER_YEAR + 1:02d}"

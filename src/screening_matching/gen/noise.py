"""Chọn và áp nhiễu có kiểm soát; mỗi nhiễu được ghi vào ``noise_manifest`` (SPEC §4A).

Nhiễu do PDF (ngắt dòng giữa từ, đảo cột, header/footer lặp) không giả lập ở đây: chúng phát sinh
thật khi render PDF rồi parse lại (``render_pdf.py``), và được ghi dưới dạng ``template``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Final

from screening_matching.gen.document import CvDocument, map_text
from screening_matching.gen.settings import NoiseSettings
from screening_matching.text.legacy_encoding import encode_tcvn3
from screening_matching.text.vietnamese import strip_diacritics, to_nfd

MISSING_FIELDS: Final = ("education", "preference", "job_dates", "summary")
TCVN3_SECTIONS: Final = ("summary", "experience", "education")


@dataclass(frozen=True, slots=True)
class NoisePlan:
    """Nhiễu được chọn cho một CV.

    Attributes:
        skill_alias: Viết kỹ năng theo alias thay vì tên chuẩn.
        heldout_alias: Dùng cả alias không có trong bảng alias.
        date_mix: Trộn nhiều kiểu ngày tháng.
        missing: Trường bị bỏ (một trong ``MISSING_FIELDS``) hoặc ``None``.
        shuffle: Xáo thứ tự các phần.
        code_mix: Trộn cụm tiếng Anh vào câu tiếng Việt.
        no_diacritics: Bỏ toàn bộ dấu.
        nfd: Lưu dạng Unicode NFD.
        tcvn3_section: Phần bị ghi bằng mã TCVN3 (chỉ lớp T) hoặc ``None``.
    """

    skill_alias: bool
    heldout_alias: bool
    date_mix: bool
    missing: str | None
    shuffle: bool
    code_mix: bool
    no_diacritics: bool
    nfd: bool
    tcvn3_section: str | None


def choose_noise(rng: random.Random, settings: NoiseSettings, lang: str, layer: str) -> NoisePlan:
    """Rút nhiễu cho một CV.

    Args:
        rng: RNG của hồ sơ.
        settings: Xác suất từng loại nhiễu.
        lang: Ngôn ngữ CV; nhiễu riêng tiếng Việt chỉ áp với ``vi``.
        layer: ``s`` hoặc ``t``; TCVN3 chỉ có ở lớp T (cần đi qua file thật).

    Returns:
        Kế hoạch nhiễu.
    """
    vi = lang == "vi"
    alias = rng.random() < settings.skill_alias
    no_diacritics = vi and rng.random() < settings.no_diacritics_vi
    # Bỏ dấu, NFD và TCVN3 loại trừ nhau: mỗi CV chỉ có một kiểu lỗi mã hóa.
    nfd = vi and not no_diacritics and rng.random() < settings.nfd_vi
    legacy = vi and layer == "t" and not (no_diacritics or nfd) and rng.random() < settings.tcvn3_vi
    return NoisePlan(
        skill_alias=alias,
        heldout_alias=alias and rng.random() < settings.heldout_alias,
        date_mix=rng.random() < settings.date_format_mix,
        missing=rng.choice(MISSING_FIELDS) if rng.random() < settings.missing_field else None,
        shuffle=rng.random() < settings.section_shuffle,
        code_mix=vi and rng.random() < settings.code_mix_vi,
        no_diacritics=no_diacritics,
        nfd=nfd,
        tcvn3_section=rng.choice(TCVN3_SECTIONS) if legacy else None,
    )


def apply_encoding_noise(doc: CvDocument, plan: NoisePlan) -> CvDocument:
    """Áp các nhiễu mã hóa chữ (bỏ dấu, NFD, TCVN3) lên CV đã render.

    Args:
        doc: CV đã render sạch.
        plan: Kế hoạch nhiễu.

    Returns:
        CV sau nhiễu.
    """
    if plan.no_diacritics:
        doc = map_text(doc, strip_diacritics)
    if plan.nfd:
        doc = map_text(doc, to_nfd)
    if plan.tcvn3_section:
        doc = map_text(doc, encode_tcvn3, {plan.tcvn3_section})
    return doc


def noise_records(
    plan: NoisePlan, aliases: dict[str, str], template: str | None
) -> list[tuple[str, dict[str, object]]]:
    """Các dòng ``noise_manifest`` của một CV.

    Args:
        plan: Kế hoạch nhiễu.
        aliases: Cách viết kỹ năng đã dùng → mã chuẩn (chỉ những cách khác tên chuẩn).
        template: Template PDF/DOCX (lớp T) hoặc ``None``.

    Returns:
        Danh sách (loại nhiễu, tham số).
    """
    flags: list[tuple[str, bool, dict[str, object]]] = [
        ("skill_alias", plan.skill_alias and bool(aliases), {"aliases": aliases}),
        ("heldout_alias", plan.heldout_alias, {}),
        ("date_format_mix", plan.date_mix, {}),
        ("missing_field", plan.missing is not None, {"field": plan.missing}),
        ("section_shuffle", plan.shuffle, {}),
        ("code_mix", plan.code_mix, {}),
        ("no_diacritics", plan.no_diacritics, {}),
        ("nfd", plan.nfd, {}),
        ("tcvn3", plan.tcvn3_section is not None, {"section": plan.tcvn3_section}),
        ("template", template is not None, {"name": template}),
    ]
    return [(kind, params) for kind, active, params in flags if active]

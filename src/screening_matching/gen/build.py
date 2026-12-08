"""Dựng bản ghi cho từng CV (hồ sơ, text hoặc file, nhiễu); chạy được song song theo khối."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from screening_matching.gen.bank import Catalog
from screening_matching.gen.document import to_text
from screening_matching.gen.model import CandidateProfile
from screening_matching.gen.noise import apply_encoding_noise, choose_noise, noise_records
from screening_matching.gen.profiles import ProfileRequest, generate_profile
from screening_matching.gen.render_cv import render_cv
from screening_matching.gen.render_docx import render_docx
from screening_matching.gen.render_pdf import PdfStyle, render_pdf
from screening_matching.gen.rng import entity_rng
from screening_matching.gen.settings import GeneratorSettings
from screening_matching.repro.hashing import canonical_json, combine_keys, sha256_bytes, sha256_text

S_PARSER_VERSION: Final = "synthetic-s-v1"
DOCS_DIRNAME: Final = "docs"
MIME: Final = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}

type Row = tuple[object, ...]


@dataclass(frozen=True, slots=True)
class GenContext:
    """Mọi thứ một worker cần để dựng CV (truyền được sang tiến trình con).

    Attributes:
        settings: Tham số bộ sinh.
        catalog: Dữ liệu tĩnh.
        docs_dir: Thư mục ghi PDF/DOCX của lớp T.
        pdf_style: Font và thời điểm metadata cho PDF.
        generator_sha256: Dấu vân tay của bộ sinh (config + code), ghi vào ``gt_cv_profile``.
    """

    settings: GeneratorSettings
    catalog: Catalog
    docs_dir: Path
    pdf_style: PdfStyle
    generator_sha256: str


@dataclass(frozen=True, slots=True)
class CvRecord:
    """Các dòng cần ghi cho một CV.

    Attributes:
        profile: Hồ sơ ground truth.
        document: Dòng ``documents``.
        text: Dòng ``doc_text`` (chỉ lớp S; lớp T có text sau bước parse ở M2).
        identity: Dòng ``identity_vault`` (chỉ lớp S, coi như đã trích xuất xong).
        noise: Các dòng ``noise_manifest``.
        profile_json: JSON của hồ sơ cho ``gt_cv_profile``.
    """

    profile: CandidateProfile
    document: Row
    text: Row | None
    identity: Row | None
    noise: list[Row]
    profile_json: str


def s_cv_id(index: int) -> str:
    """Mã CV lớp S.

    Args:
        index: Chỉ số từ 0.

    Returns:
        Mã ``cv-s-0000001``.
    """
    return f"cv-s-{index + 1:07d}"


def t_cv_id(index: int) -> str:
    """Mã CV lớp T.

    Args:
        index: Chỉ số từ 0.

    Returns:
        Mã ``cv-t-00001``.
    """
    return f"cv-t-{index + 1:05d}"


def build_cv(ctx: GenContext, request: ProfileRequest) -> CvRecord:
    """Sinh hồ sơ, render và chuẩn bị mọi dòng cần ghi cho một CV.

    Args:
        ctx: Ngữ cảnh sinh.
        request: Mã, lớp, ràng buộc.

    Returns:
        Bản ghi CV.
    """
    rng = entity_rng(ctx.settings.seed, f"cv-{request.layer}", request.cv_id)
    profile = generate_profile(rng, ctx.settings, ctx.catalog, request)
    plan = choose_noise(rng, ctx.settings.noise, profile.lang, profile.layer)
    clean, aliases = render_cv(rng, ctx.catalog, ctx.settings.length, profile, plan)
    doc = apply_encoding_noise(clean, plan)
    if profile.layer == "s":
        text = to_text(doc)
        content_hash = sha256_text(text)
        document: Row = (profile.cv_id, "cv", f"synthetic:s/{profile.cv_id}", MIME["txt"],
                         profile.submitted_at, None, content_hash)  # fmt: skip
        text_row: Row | None = (profile.cv_id, text, S_PARSER_VERSION,
                                combine_keys(content_hash, S_PARSER_VERSION))  # fmt: skip
        identity = _identity_row(profile)
        template = None
    else:
        template = rng.choice(ctx.settings.docs.templates)
        suffix = "pdf" if template.startswith("pdf") else "docx"
        data = (
            render_pdf(doc, template, ctx.pdf_style)
            if suffix == "pdf"
            else render_docx(doc, template, ctx.pdf_style.created)
        )
        name = f"{profile.cv_id}.{suffix}"
        (ctx.docs_dir / name).write_bytes(data)
        document = (profile.cv_id, "cv", f"{DOCS_DIRNAME}/{name}", MIME[suffix],
                    profile.submitted_at, None, sha256_bytes(data))  # fmt: skip
        text_row, identity = None, None
    noise: list[Row] = [
        (profile.cv_id, kind, canonical_json(params))
        for kind, params in noise_records(plan, aliases, template)
    ]
    return CvRecord(
        profile=profile,
        document=document,
        text=text_row,
        identity=identity,
        noise=noise,
        profile_json=canonical_json(profile.to_dict()),
    )


def build_range(ctx: GenContext, layer: str, bounds: tuple[int, int]) -> list[CvRecord]:
    """Dựng một khối CV liên tiếp của một lớp (đơn vị công việc của process pool).

    Args:
        ctx: Ngữ cảnh sinh.
        layer: ``s`` hoặc ``t``.
        bounds: Khoảng chỉ số ``[đầu, cuối)``.

    Returns:
        Các bản ghi theo thứ tự chỉ số.
    """
    make_id = s_cv_id if layer == "s" else t_cv_id
    return [build_cv(ctx, ProfileRequest(make_id(index), layer)) for index in range(*bounds)]


def build_requests(ctx: GenContext, requests: list[ProfileRequest]) -> list[CvRecord]:
    """Dựng các CV theo danh sách yêu cầu cho sẵn (hard negative).

    Args:
        ctx: Ngữ cảnh sinh.
        requests: Yêu cầu.

    Returns:
        Các bản ghi theo thứ tự yêu cầu.
    """
    return [build_cv(ctx, request) for request in requests]


def docs_created_at(settings: GeneratorSettings) -> datetime:
    """Thời điểm cố định ghi vào metadata PDF/DOCX (nửa đêm ngày ``as_of``).

    Args:
        settings: Tham số bộ sinh.

    Returns:
        Thời điểm UTC.
    """
    as_of = settings.as_of
    return datetime(as_of.year, as_of.month, as_of.day, tzinfo=UTC)


def _identity_row(profile: CandidateProfile) -> Row:
    """Dòng ``identity_vault``."""
    who = profile.identity
    grad_years = json.dumps(sorted(item.end_year for item in profile.education))
    return (profile.cv_id, who.full_name, who.birth_year, grad_years, who.gender, who.phone,
            who.email, who.address, None, "{}")  # fmt: skip

"""Kiểm tra render CV: định dạng ngày, nhiễu, tất định của PDF/DOCX."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from screening_matching.gen.build import build_cv
from screening_matching.gen.dates import format_month
from screening_matching.gen.document import CvDocument, to_text
from screening_matching.gen.noise import NoisePlan, apply_encoding_noise
from screening_matching.gen.profiles import ProfileRequest, generate_profile
from screening_matching.gen.render_cv import render_cv
from screening_matching.gen.render_docx import ZIP_EPOCH, render_docx
from screening_matching.gen.render_pdf import render_pdf
from screening_matching.gen.rng import entity_rng
from tests.gen_helpers import fonts_available, make_context, real_catalog, small_settings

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


def test_month_styles() -> None:
    """Các kiểu ngày tháng của nhiễu date_format_mix."""
    assert format_month("2021-03", "mm/yyyy") == "03/2021"
    assert format_month("2021-03", "Tm/yyyy") == "T3/2021"
    assert format_month("2021-03", "mon yyyy") == "Mar 2021"
    assert format_month("2021-03", "yyyy-mm") == "2021-03"


def _document(seed: int = 7) -> tuple[str, CvDocument]:
    """Render một hồ sơ sạch."""
    settings, catalog = small_settings(), real_catalog()
    rng = entity_rng(seed, "test", 0)
    profile = generate_profile(rng, settings, catalog, ProfileRequest("cv-x", "t"))
    doc, _ = render_cv(rng, catalog, settings.length, profile, CLEAN)
    return profile.identity.full_name, doc


def test_render_is_deterministic() -> None:
    """Cùng RNG cho cùng văn bản."""
    _, first = _document()
    _, second = _document()
    assert first == second


def test_no_diacritics_noise_removes_accents() -> None:
    """Nhiễu bỏ dấu chỉ còn ký tự không dấu trong toàn CV."""
    _, doc = _document()
    plan = replace(CLEAN, no_diacritics=True)
    text = to_text(apply_encoding_noise(doc, plan))
    assert not any(char in text for char in "ăâđêôơưáàảãạ")


def test_docx_zip_has_fixed_timestamps() -> None:
    """Mọi mục trong zip DOCX có thời điểm cố định, hai lần render giống từng byte."""
    _, doc = _document()
    created = small_settings().as_of
    stamp = datetime(created.year, created.month, created.day, tzinfo=UTC)
    first = render_docx(doc, "docx_modern", stamp)
    second = render_docx(doc, "docx_modern", stamp)
    assert first == second
    infos = zipfile.ZipFile(io.BytesIO(first)).infolist()
    assert all(info.date_time == ZIP_EPOCH for info in infos)


@pytest.mark.parametrize("template", ["pdf_classic", "pdf_two_column", "pdf_hyphenated"])
def test_pdf_is_deterministic(tmp_path: Path, template: str) -> None:
    """Hai lần render PDF giống từng byte."""
    if not fonts_available():
        pytest.skip("cần font Arial")
    ctx = make_context(tmp_path)
    _, doc = _document()
    first = render_pdf(doc, template, ctx.pdf_style)
    assert first == render_pdf(doc, template, ctx.pdf_style)
    assert first.startswith(b"%PDF")


def test_build_cv_records_noise(tmp_path: Path) -> None:
    """Bản ghi CV lớp S có text, danh tính và nhiễu ghi theo mã CV."""
    ctx = make_context(tmp_path)
    record = build_cv(ctx, ProfileRequest("cv-s-0000001", "s"))
    assert record.text is not None
    assert record.identity is not None
    assert all(row[0] == "cv-s-0000001" for row in record.noise)

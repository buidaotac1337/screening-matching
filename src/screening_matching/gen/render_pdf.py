"""Render ``CvDocument`` ra PDF theo ba template (lớp T, SPEC §4A).

Lỗi đặc trưng của PDF phát sinh thật khi parse lại, không giả lập trên chuỗi:

- ``pdf_classic``: header/footer lặp lại trên mọi trang.
- ``pdf_two_column``: hai cột được vẽ xen kẽ theo từng hàng, nên text trích ra bị trộn cột.
- ``pdf_hyphenated``: cột hẹp, từ dài bị ngắt giữa chừng bằng dấu gạch nối.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from screening_matching.gen.document import CvDocument, section_lines

FONT: Final = "body"
LINE_H: Final = 5.0
PAGE_BOTTOM: Final = 275.0
SIDEBAR_KEYS: Final = frozenset({"contact", "skills", "languages", "learning", "preference"})
HYPHEN_MIN_WORD: Final = 6
HYPHEN_MIN_SPACE: Final = 0.15
PRODUCER: Final = "screening-matching synthetic generator"


@dataclass(frozen=True, slots=True)
class PdfStyle:
    """Font và thời điểm cố định để PDF sinh lại giống hệt từng byte.

    Attributes:
        regular: File font thường.
        bold: File font đậm.
        created: Thời điểm ghi vào metadata PDF.
    """

    regular: Path
    bold: Path
    created: datetime


class _CvPdf(FPDF):
    """PDF có header/footer lặp lại (tên ứng viên, số trang)."""

    def __init__(self, style: PdfStyle, running_header: str) -> None:
        super().__init__(format="A4")
        self.running_header = running_header
        self.add_font(FONT, "", style.regular)
        self.add_font(FONT, "B", style.bold)
        self.set_creation_date(style.created)
        self.set_producer(PRODUCER)
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(15, 18, 15)

    def header(self) -> None:
        """Header lặp lại trên mọi trang."""
        if not self.running_header:
            return
        self.set_font(FONT, "", 8)
        self.set_y(8)
        self.cell(0, 4, self.running_header, align="R")
        self.set_y(18)

    def footer(self) -> None:
        """Footer lặp lại: số trang."""
        if not self.running_header:
            return
        self.set_font(FONT, "", 8)
        self.set_y(-12)
        self.cell(0, 4, f"{self.page_no()}", align="C")


def render_pdf(doc: CvDocument, template: str, style: PdfStyle) -> bytes:
    """Render một CV ra PDF.

    Args:
        doc: CV.
        template: ``pdf_classic``, ``pdf_two_column`` hoặc ``pdf_hyphenated``.
        style: Font và thời điểm metadata.

    Returns:
        Nội dung file PDF.

    Raises:
        ValueError: Nếu template không hỗ trợ.
    """
    if template == "pdf_classic":
        pdf = _CvPdf(style, f"CV - {doc.name}")
        pdf.add_page()
        _classic(pdf, doc)
    elif template == "pdf_two_column":
        pdf = _CvPdf(style, "")
        pdf.add_page()
        _two_column(pdf, doc)
    elif template == "pdf_hyphenated":
        pdf = _CvPdf(style, "")
        pdf.add_page()
        _hyphenated(pdf, doc)
    else:
        msg = f"template PDF không hỗ trợ: {template}"
        raise ValueError(msg)
    return bytes(pdf.output())


def _classic(pdf: _CvPdf, doc: CvDocument) -> None:
    """Một cột, tiêu đề đậm, gạch đầu dòng."""
    pdf.set_font(FONT, "B", 16)
    pdf.multi_cell(0, 8, doc.name, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(FONT, "", 11)
    pdf.multi_cell(0, 6, doc.headline, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    for section in doc.sections:
        pdf.ln(2)
        pdf.set_font(FONT, "B", 12)
        pdf.multi_cell(0, 7, section.title.upper(), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        for line, bold in section_lines(section, "• "):
            pdf.set_font(FONT, "B" if bold else "", 10)
            pdf.multi_cell(0, LINE_H, line, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _two_column(pdf: _CvPdf, doc: CvDocument) -> None:
    """Cột trái (liên hệ, kỹ năng) và cột phải (kinh nghiệm), vẽ xen kẽ từng hàng."""
    left_w, gap = 58.0, 6.0
    right_w = pdf.epw - left_w - gap
    left: list[tuple[str, bool]] = [(doc.name, True)]
    right: list[tuple[str, bool]] = [(doc.headline, True)]
    for section in doc.sections:
        target = left if section.key in SIDEBAR_KEYS else right
        target.extend([("", False), (section.title.upper(), True), *section_lines(section, "• ")])
    left_rows = _wrap(pdf, left, left_w)
    right_rows = _wrap(pdf, right, right_w)
    x_left, x_right = pdf.l_margin, pdf.l_margin + left_w + gap
    for index in range(max(len(left_rows), len(right_rows))):
        if pdf.get_y() + LINE_H > PAGE_BOTTOM:
            pdf.add_page()
        y = pdf.get_y()
        for rows, x, width in ((left_rows, x_left, left_w), (right_rows, x_right, right_w)):
            if index < len(rows):
                text, bold = rows[index]
                pdf.set_font(FONT, "B" if bold else "", 9)
                pdf.set_xy(x, y)
                pdf.cell(width, LINE_H, text)
        pdf.set_xy(x_left, y + LINE_H)


def _hyphenated(pdf: _CvPdf, doc: CvDocument) -> None:
    """Cột hẹp, ngắt từ dài bằng dấu gạch nối."""
    width = 105.0
    pdf.set_font(FONT, "B", 14)
    pdf.cell(width, 7, doc.name)
    pdf.ln(7)
    lines: list[tuple[str, bool]] = [(doc.headline, False)]
    for section in doc.sections:
        lines.extend([("", False), (section.title.upper(), True), *section_lines(section, "• ")])
    for text, bold in lines:
        pdf.set_font(FONT, "B" if bold else "", 10)
        for row in _hyphen_wrap(pdf, text, width):
            if pdf.get_y() + LINE_H > PAGE_BOTTOM:
                pdf.add_page()
            pdf.cell(width, LINE_H, row)
            pdf.ln(LINE_H)


def _wrap(pdf: _CvPdf, items: list[tuple[str, bool]], width: float) -> list[tuple[str, bool]]:
    """Ngắt dòng theo độ rộng cột (ngắt ở khoảng trắng)."""
    rows: list[tuple[str, bool]] = []
    for text, bold in items:
        if not text:
            rows.append(("", False))
            continue
        pdf.set_font(FONT, "B" if bold else "", 9)
        rows.extend((row, bold) for row in _word_wrap(pdf, text, width))
    return rows


def _word_wrap(pdf: _CvPdf, text: str, width: float) -> list[str]:
    """Ngắt dòng tham lam ở khoảng trắng."""
    rows: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if current and pdf.get_string_width(candidate) > width:
            rows.append(current)
            current = word
        else:
            current = candidate
    rows.append(current)
    return rows


def _hyphen_wrap(pdf: _CvPdf, text: str, width: float) -> list[str]:
    """Ngắt dòng; từ dài không vừa chỗ trống thì bị cắt đôi kèm dấu gạch nối."""
    if not text:
        return [""]
    rows: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}" if current else word
        if pdf.get_string_width(candidate) <= width:
            current = candidate
            continue
        prefix = f"{current} " if current else ""
        space = width - pdf.get_string_width(prefix)
        cut = _fit_prefix(pdf, word, space) if len(word) >= HYPHEN_MIN_WORD else 0
        if space >= HYPHEN_MIN_SPACE * width and 2 <= cut <= len(word) - 2:  # noqa: PLR2004 -- giữ ≥2 ký tự mỗi bên
            rows.append(f"{prefix}{word[:cut]}-")
            current = word[cut:]
        else:
            rows.append(current)
            current = word
    rows.append(current)
    return [row for row in rows if row]


def _fit_prefix(pdf: _CvPdf, word: str, space: float) -> int:
    """Số ký tự đầu của ``word`` (kèm dấu gạch nối) vừa với ``space``."""
    for cut in range(len(word) - 1, 0, -1):
        if pdf.get_string_width(f"{word[:cut]}-") <= space:
            return cut
    return 0

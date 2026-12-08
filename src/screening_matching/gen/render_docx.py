"""Render ``CvDocument`` ra DOCX theo hai template (lớp T, SPEC §4A).

- ``docx_table``: mỗi phần là một hàng của bảng hai cột (tiêu đề | nội dung).
- ``docx_modern``: tiêu đề dạng Heading, gạch đầu dòng dạng List Bullet, tên nằm ở header trang.

File DOCX là zip; thời điểm trong zip và metadata được cố định để sinh lại giống từng byte.
"""

from __future__ import annotations

import io
import zipfile
from datetime import datetime
from typing import Final

from docx import Document
from docx.document import Document as DocxDocument
from docx.shared import Pt

from screening_matching.gen.document import ENTRIES_KIND, CvDocument, section_lines

ZIP_EPOCH: Final = (1980, 1, 1, 0, 0, 0)


def render_docx(doc: CvDocument, template: str, created: datetime) -> bytes:
    """Render một CV ra DOCX.

    Args:
        doc: CV.
        template: ``docx_table`` hoặc ``docx_modern``.
        created: Thời điểm ghi vào metadata.

    Returns:
        Nội dung file DOCX.

    Raises:
        ValueError: Nếu template không hỗ trợ.
    """
    document = Document()
    if template == "docx_table":
        _table(document, doc)
    elif template == "docx_modern":
        _modern(document, doc)
    else:
        msg = f"template DOCX không hỗ trợ: {template}"
        raise ValueError(msg)
    props = document.core_properties
    props.author = ""
    props.last_modified_by = ""
    props.created = created
    props.modified = created
    props.revision = 1
    buffer = io.BytesIO()
    document.save(buffer)
    return _normalize_zip(buffer.getvalue())


def _table(document: DocxDocument, doc: CvDocument) -> None:
    """Bảng hai cột: tiêu đề phần | nội dung."""
    title = document.add_paragraph()
    run = title.add_run(doc.name)
    run.bold = True
    run.font.size = Pt(16)
    document.add_paragraph(doc.headline)
    table = document.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for section in doc.sections:
        cells = table.add_row().cells
        cells[0].text = section.title
        content = cells[1]
        first = True
        for text, bold in section_lines(section, "- "):
            paragraph = content.paragraphs[0] if first else content.add_paragraph()
            first = False
            paragraph.add_run(text).bold = bold


def _modern(document: DocxDocument, doc: CvDocument) -> None:
    """Heading + List Bullet; tên lặp lại ở header trang."""
    header = document.sections[0].header
    header.paragraphs[0].text = f"{doc.name} - {doc.headline}"
    document.add_heading(doc.name, level=0)
    document.add_paragraph(doc.headline)
    for section in doc.sections:
        document.add_heading(section.title, level=1)
        for entry in section.entries:
            if entry.heading:
                document.add_paragraph().add_run(entry.heading).bold = True
            if entry.meta:
                document.add_paragraph(entry.meta)
            style = "List Bullet" if section.kind == ENTRIES_KIND else None
            for line in entry.lines:
                document.add_paragraph(line, style=style)


def _normalize_zip(data: bytes) -> bytes:
    """Ghi lại zip với thời điểm cố định cho mọi mục (python-docx dùng giờ hiện tại)."""
    source = zipfile.ZipFile(io.BytesIO(data))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():
            fixed = zipfile.ZipInfo(info.filename, date_time=ZIP_EPOCH)
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.external_attr = info.external_attr
            target.writestr(fixed, source.read(info.filename))
    return output.getvalue()

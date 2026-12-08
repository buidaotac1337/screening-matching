"""PDF/DOCX/text → text thuần, kèm sửa lỗi mã hóa chữ tiếng Việt trước khi đưa vào SLM.

Không OCR (SPEC §1.2). Lỗi đặc trưng của PDF (trộn cột, ngắt giữa từ, header/footer lặp) được
giữ nguyên: đó là đầu vào thật mà SLM phải chịu được. Riêng lỗi mã hóa (NFD, TCVN3) được sửa ở
đây vì sửa tất định rẻ hơn nhiều so với bắt SLM tự đoán (SPEC §4D bước 1).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from importlib.metadata import version
from typing import Final

from docx import Document
from pypdf import PdfReader

from screening_matching.repro.hashing import combine_keys
from screening_matching.text.legacy_encoding import decode_tcvn3, looks_like_tcvn3
from screening_matching.text.vietnamese import to_nfc

REPAIR_VERSION: Final = "repair-v1"
PDF_MIME: Final = "application/pdf"
DOCX_MIME: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT_MIME: Final = "text/plain"


class UnsupportedDocumentError(ValueError):
    """Định dạng không hỗ trợ (ví dụ ảnh scan cần OCR)."""


@dataclass(frozen=True, slots=True)
class ParsedText:
    """Kết quả parse một tài liệu.

    Attributes:
        text: Text đã sửa mã hóa.
        parser_version: Phiên bản bộ parse (thư viện + bước sửa), nằm trong ``text_key``.
        repaired_lines: Số dòng được giải mã từ TCVN3.
    """

    text: str
    parser_version: str
    repaired_lines: int


def parser_version() -> str:
    """Chuỗi phiên bản của bộ parse: đổi thư viện hay bước sửa thì ``text_key`` đổi theo.

    Returns:
        Ví dụ ``pypdf-6.1.0;python-docx-1.2.0;repair-v1``.
    """
    return f"pypdf-{version('pypdf')};python-docx-{version('python-docx')};{REPAIR_VERSION}"


def text_key(content_hash: str, version_label: str) -> str:
    """Cache key của bước parse (SPEC §4F).

    Args:
        content_hash: sha256 của file gốc.
        version_label: Phiên bản bộ parse.

    Returns:
        ``H(content_hash, parser_version)``.
    """
    return combine_keys(content_hash, version_label)


def parse_document(data: bytes, mime: str) -> ParsedText:
    """Trích text từ một tài liệu.

    Args:
        data: Nội dung file.
        mime: Kiểu MIME ghi trong ``documents``.

    Returns:
        Text đã sửa mã hóa.

    Raises:
        UnsupportedDocumentError: Nếu MIME không hỗ trợ.
    """
    if mime == PDF_MIME:
        raw = _pdf_text(data)
    elif mime == DOCX_MIME:
        raw = _docx_text(data)
    elif mime == TEXT_MIME:
        raw = data.decode("utf-8")
    else:
        msg = f"không hỗ trợ định dạng {mime} (PoC không OCR)"
        raise UnsupportedDocumentError(msg)
    text, repaired = repair_text(raw)
    return ParsedText(text=text, parser_version=parser_version(), repaired_lines=repaired)


def repair_text(text: str) -> tuple[str, int]:
    """Đưa về NFC và giải mã các dòng TCVN3.

    Args:
        text: Text thô.

    Returns:
        (text đã sửa, số dòng đã giải mã TCVN3).
    """
    lines = to_nfc(text).splitlines()
    repaired = 0
    for index, line in enumerate(lines):
        if looks_like_tcvn3(line):
            lines[index] = decode_tcvn3(line)
            repaired += 1
    return "\n".join(line.rstrip() for line in lines).strip() + "\n", repaired


def _pdf_text(data: bytes) -> str:
    """Text của mọi trang PDF theo thứ tự trong content stream."""
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    """Text DOCX: header trang, rồi đoạn văn và bảng theo thứ tự xuất hiện."""
    document = Document(io.BytesIO(data))
    lines: list[str] = []
    for section in document.sections:
        lines.extend(paragraph.text for paragraph in section.header.paragraphs)
    for block in document.iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                for cell in row.cells:
                    lines.extend(paragraph.text for paragraph in cell.paragraphs)
        else:
            lines.append(block.text)
    return "\n".join(lines)

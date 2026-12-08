"""Cấu trúc trung gian của một CV đã render, dùng chung cho text (lớp S) và PDF/DOCX (lớp T)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Final

LIST_KIND: Final = "list"
ENTRIES_KIND: Final = "entries"


@dataclass(frozen=True, slots=True)
class Entry:
    """Một mục trong một phần của CV.

    Attributes:
        heading: Dòng tiêu đề (chức danh | công ty); rỗng với phần dạng danh sách.
        meta: Dòng phụ (khoảng thời gian, năm tốt nghiệp); có thể rỗng.
        lines: Các dòng nội dung (gạch đầu dòng với phần ``entries``).
    """

    heading: str
    meta: str
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Section:
    """Một phần của CV.

    Attributes:
        key: Mã phần (``experience``, ``skills``...).
        title: Tiêu đề hiển thị.
        kind: ``list`` (dòng phẳng) hoặc ``entries`` (tiêu đề + gạch đầu dòng).
        entries: Nội dung.
    """

    key: str
    title: str
    kind: str
    entries: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class CvDocument:
    """CV đã render, chưa gắn với định dạng file.

    Attributes:
        name: Họ tên.
        headline: Chức danh.
        sections: Các phần theo thứ tự hiển thị.
    """

    name: str
    headline: str
    sections: tuple[Section, ...]

    def section(self, key: str) -> Section | None:
        """Tìm một phần theo mã.

        Args:
            key: Mã phần.

        Returns:
            Phần tìm thấy hoặc ``None``.
        """
        return next((item for item in self.sections if item.key == key), None)


def map_text(
    doc: CvDocument, transform: Callable[[str], str], keys: set[str] | None = None
) -> CvDocument:
    """Áp một phép biến đổi chuỗi lên mọi chuỗi (hoặc chỉ các phần trong ``keys``).

    Args:
        doc: CV.
        transform: Hàm biến đổi.
        keys: Chỉ áp lên các phần này; ``None`` là áp lên toàn bộ, kể cả tên và chức danh.

    Returns:
        CV mới.
    """
    sections = tuple(
        _map_section(section, transform) if keys is None or section.key in keys else section
        for section in doc.sections
    )
    if keys is None:
        return CvDocument(transform(doc.name), transform(doc.headline), sections)
    return replace(doc, sections=sections)


def to_text(doc: CvDocument) -> str:
    """Ghép CV thành text thuần (lớp S).

    Args:
        doc: CV.

    Returns:
        Text, các phần cách nhau một dòng trống, kết thúc bằng xuống dòng.
    """
    blocks = [f"{doc.name}\n{doc.headline}"]
    for section in doc.sections:
        lines = [section.title.upper()]
        for entry in section.entries:
            lines.extend(item for item in (entry.heading, entry.meta) if item)
            prefix = "- " if section.kind == ENTRIES_KIND else ""
            lines.extend(f"{prefix}{line}" for line in entry.lines)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def word_count(doc: CvDocument) -> int:
    """Đếm số từ (tách theo khoảng trắng) để điều chỉnh độ dài khi render.

    Args:
        doc: CV.

    Returns:
        Số từ.
    """
    return len(to_text(doc).split())


def section_lines(section: Section, bullet: str) -> list[tuple[str, bool]]:
    """Trải phẳng một phần thành các dòng (text, đậm?) cho template PDF/DOCX.

    Args:
        section: Phần của CV.
        bullet: Ký hiệu đặt trước mỗi gạch đầu dòng của phần ``entries``.

    Returns:
        Các dòng; tiêu đề mục là dòng đậm.
    """
    lines: list[tuple[str, bool]] = []
    for entry in section.entries:
        if entry.heading:
            lines.append((entry.heading, True))
        if entry.meta:
            lines.append((entry.meta, False))
        prefix = bullet if section.kind == ENTRIES_KIND else ""
        lines.extend((f"{prefix}{line}", False) for line in entry.lines)
    return lines


def _map_section(section: Section, transform: Callable[[str], str]) -> Section:
    """Áp phép biến đổi lên mọi chuỗi của một phần."""
    entries = tuple(
        Entry(transform(entry.heading), transform(entry.meta), tuple(map(transform, entry.lines)))
        for entry in section.entries
    )
    return Section(section.key, transform(section.title), section.kind, entries)

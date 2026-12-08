"""Nạp CV mẫu cho phép đo trích xuất."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class CvFixture:
    """Một CV mẫu, tên file dạng ``<ngôn ngữ>_<độ dài>.txt``.

    Attributes:
        name: Tên file không phần mở rộng.
        language: Mã ngôn ngữ (``vi``, ``en``).
        length_class: Nhóm độ dài (``short``, ``median``, ``long``).
        text: Nội dung CV.
    """

    name: str
    language: str
    length_class: str
    text: str


def load_fixtures(directory: Path) -> list[CvFixture]:
    """Đọc mọi CV mẫu trong thư mục, sắp theo tên.

    Args:
        directory: Thư mục chứa file ``.txt``.

    Returns:
        Danh sách CV mẫu.
    """
    fixtures: list[CvFixture] = []
    for path in sorted(directory.glob("*.txt")):
        language, _, length_class = path.stem.partition("_")
        fixtures.append(
            CvFixture(
                name=path.stem,
                language=language,
                length_class=length_class,
                text=path.read_text(encoding="utf-8"),
            )
        )
    return fixtures

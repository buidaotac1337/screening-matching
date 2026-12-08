"""Hook ``commit-msg``: chặn trailer ``Co-Authored-By`` theo quy ước dự án.

Pre-commit gọi script với đường dẫn file chứa commit message làm tham số đầu tiên.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Final

from screening_matching.console import use_utf8_output

FORBIDDEN_TRAILER: Final = re.compile(r"^[ \t]*co-authored-by[ \t]*:", re.IGNORECASE)


def find_forbidden_trailers(message: str) -> list[int]:
    """Tìm các dòng chứa trailer bị cấm.

    Bỏ qua dòng chú thích bắt đầu bằng ``#`` mà git tự thêm vào message.

    Args:
        message: Toàn bộ commit message.

    Returns:
        Số dòng (đếm từ 1) của từng trailer bị cấm.
    """
    return [
        number
        for number, line in enumerate(message.splitlines(), start=1)
        if not line.startswith("#") and FORBIDDEN_TRAILER.match(line)
    ]


def main(argv: list[str]) -> int:
    """Điểm vào dòng lệnh.

    Args:
        argv: Tham số dòng lệnh; ``argv[1]`` là đường dẫn file commit message.

    Returns:
        ``0`` nếu hợp lệ, ``1`` nếu có trailer bị cấm hoặc thiếu tham số.
    """
    use_utf8_output()
    if len(argv) < 2:  # noqa: PLR2004 - cần đúng tên script và một đường dẫn
        sys.stderr.write("thiếu đường dẫn file commit message\n")
        return 1
    message = Path(argv[1]).read_text(encoding="utf-8")
    lines = find_forbidden_trailers(message)
    for number in lines:
        sys.stderr.write(f"dòng {number}: dự án không dùng trailer Co-Authored-By\n")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Chạy API: ``uv run poe serve --workers 4 --cpus 0-7``.

Mỗi worker uvicorn là một tiến trình có kết nối SQLite chỉ đọc riêng (B9). ``--cpus`` ghim tiến
trình server vào một nhóm lõi để bộ sinh tải chạy trên nhóm lõi khác (SPEC §5.4).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import psutil
import uvicorn

from screening_matching.api.state import DB_ENV, GT_ENV
from screening_matching.console import setup_cli_logging


def parse_cpus(spec: str) -> list[int]:
    """Đọc danh sách lõi dạng ``0-3,6``.

    Args:
        spec: Chuỗi lõi.

    Returns:
        Chỉ số lõi.
    """
    cpus: list[int] = []
    for part in spec.split(","):
        if "-" in part:
            low, high = part.split("-")
            cpus.extend(range(int(low), int(high) + 1))
        elif part:
            cpus.append(int(part))
    return cpus


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--cpus", default="", help="Ghim server vào các lõi này, ví dụ 0-7")
    parser.add_argument(
        "--ground-truth", action="store_true", help="Cho màn trace xem ground truth"
    )
    args = parser.parse_args()
    os.environ[DB_ENV] = str(args.db)
    os.environ[GT_ENV] = "1" if args.ground_truth else "0"
    if args.cpus:
        # Tiến trình con (worker) thừa hưởng affinity của tiến trình cha.
        psutil.Process().cpu_affinity(parse_cpus(args.cpus))
    uvicorn.run(
        "screening_matching.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        workers=args.workers,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()

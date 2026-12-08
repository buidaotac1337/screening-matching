"""Thông tin máy chủ và mã nguồn đưa vào manifest."""

from __future__ import annotations

import platform
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class HostInfo:
    """Hệ điều hành và phiên bản runtime.

    Attributes:
        os: Tên và phiên bản hệ điều hành.
        python: Phiên bản Python.
        sqlite: Phiên bản thư viện SQLite mà Python dùng.
    """

    os: str
    python: str
    sqlite: str


@dataclass(frozen=True, slots=True)
class GitInfo:
    """Trạng thái mã nguồn tại thời điểm chạy.

    Attributes:
        sha: Commit hiện tại, hoặc ``"unknown"`` nếu không đọc được.
        dirty: Có thay đổi chưa commit hay không.
    """

    sha: str
    dirty: bool


def probe_host() -> HostInfo:
    """Đọc thông tin hệ điều hành, Python và SQLite.

    Returns:
        Thông tin máy chủ.
    """
    return HostInfo(
        os=f"{platform.system()} {platform.release()} ({platform.version()})",
        python=platform.python_version(),
        sqlite=sqlite3.sqlite_version,
    )


def probe_git(root: Path) -> GitInfo:
    """Đọc commit hiện tại và trạng thái dirty của repo.

    Args:
        root: Thư mục gốc repo.

    Returns:
        Thông tin git; ``sha="unknown"`` nếu git không có hoặc không phải repo.
    """
    try:
        sha = _git(root, "rev-parse", "HEAD").strip()
        dirty = bool(_git(root, "status", "--porcelain").strip())
    except (OSError, subprocess.CalledProcessError):
        return GitInfo(sha="unknown", dirty=True)
    return GitInfo(sha=sha, dirty=dirty)


def _git(root: Path, *args: str) -> str:
    """Chạy một lệnh git chỉ đọc và trả stdout."""
    # Lệnh git cố định do code dựng, không có đầu vào từ người dùng.
    completed = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return completed.stdout

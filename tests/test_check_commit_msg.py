"""Test cho ``tools.check_commit_msg``."""

from __future__ import annotations

from pathlib import Path

from tools.check_commit_msg import find_forbidden_trailers, main


def test_detects_trailer_case_insensitive() -> None:
    """Trailer bị bắt bất kể chữ hoa hay thường."""
    message = "Add x\n\nBody\n\nco-authored-by: Someone <a@b.c>\n"
    assert find_forbidden_trailers(message) == [5]


def test_ignores_git_comment_lines() -> None:
    """Dòng chú thích ``#`` của git không bị tính."""
    assert find_forbidden_trailers("Add x\n# Co-Authored-By: template\n") == []


def test_main_returns_nonzero_for_forbidden_trailer(tmp_path: Path) -> None:
    """Hook trả mã lỗi khi message có trailer bị cấm."""
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("Add x\n\nCo-Authored-By: Bot <b@c.d>\n", encoding="utf-8")
    assert main(["hook", str(message_file)]) == 1


def test_main_accepts_clean_message(tmp_path: Path) -> None:
    """Message không có trailer bị cấm thì hợp lệ."""
    message_file = tmp_path / "COMMIT_EDITMSG"
    message_file.write_text("Add x\n\nWhy it matters.\n", encoding="utf-8")
    assert main(["hook", str(message_file)]) == 0

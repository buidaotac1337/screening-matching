"""Kiểm tra dựng bản thiết kế nháp: bảng, đọc kết quả, ngân sách §10.3, trích mục SPEC."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.report.md import Results, dig, fmt, items, table
from benchmarks.report.sections_arch import architecture
from benchmarks.report.sections_meta import spec_section
from benchmarks.report.sections_perf import budget
from screening_matching.config.paths import find_repo_root


def test_table_and_formatting() -> None:
    """Bảng Markdown có hàng tiêu đề; số thực làm tròn; None thành gạch ngang."""
    out = table(["a", "b"], [[1.23456, None], [True, "x"]])
    assert out.splitlines()[1] == "|---|---|"
    assert "| 1.235 | – |" in out
    assert fmt(2.0) == "2"
    assert dig({"a": [{"b": 3}]}, "a", 0, "b") == 3
    assert dig({"a": 1}, "a", "b") is None
    assert items({"a": 1}, "a") == []


def test_budget_uses_measured_rate(tmp_path: Path) -> None:
    """Ngân sách tính từ CV/phút đo được; thiếu kết quả thì ghi lệnh cần chạy."""
    results = Results(tmp_path)
    assert "Chưa đo" in budget(results, "m")
    (tmp_path / "extraction").mkdir()
    arms = [{"arm": {"model": "m", "grammar": True}, "speed": {"cv_per_min": 20.0}}]
    (tmp_path / "extraction" / "bakeoff.json").write_text(json.dumps({"arms": arms}))
    params = {"window_months": 24, "monthly_cvs": 2000, "archive_cvs": 400000, "daily_cvs": 200,
              "lazy_cap_per_jd": 200, "open_jds": 50}  # fmt: skip
    (tmp_path / "capacity.json").write_text(json.dumps({"budget_params": params, "throughput": []}))
    out = budget(results, "m")
    assert "R = 20.0" in out
    assert "10.0 phút" in out
    assert "40.0 giờ" in out


def test_spec_sections_and_architecture() -> None:
    """Checklist §7 được trích nguyên văn; bảng ánh xạ có đủ topic External Worker."""
    checklist = spec_section(find_repo_root().root / "SPEC.md", 7)
    assert checklist.startswith("### 7. Integration checklist")
    assert "## 8." not in checklist
    arch = architecture()
    for topic in ("cv-match-n1", "jd-funnel", "mn-assign"):
        assert topic in arch

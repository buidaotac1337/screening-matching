"""Kiểm tra các bước thuần của ingestion: kiểm output, mốc thời gian, tách IR, prompt."""

from __future__ import annotations

import json

from screening_matching.config.paths import find_repo_root
from screening_matching.ingestion.ir import job_months, month_index, split_ir, total_years
from screening_matching.ingestion.prompt import load_schema, render_system_prompt
from screening_matching.ingestion.validate import ungrounded_values, validate_output
from screening_matching.skills.config import build_normalizer

SUBMITTED = 2026 * 12 + 5  # tháng 6/2026
FORBIDDEN = {"identity", "full_name", "birth_year", "email", "phone", "school", "end_year"}


def _ir() -> dict[str, object]:
    """IR thô hợp lệ tối thiểu."""
    return {
        "identity": {"full_name": "Nguyễn Văn A", "birth_year": 1995, "email": None, "phone": None},
        "headline": "Java Developer",
        "location": "Hà Nội",
        "experiences": [
            {
                "title": "Java Developer",
                "company": "Alpha JSC",
                "start": "2024-01",
                "end": "present",
                "skills": ["Java", "Spring Boot"],
            }
        ],
        "education": [
            {"degree": "bachelor", "field": "CNTT", "school": "Đại học Mẫu", "end_year": 2017}
        ],
        "skills": ["Java", "ReactJS", "lập trình Python"],
        "learning": ["Kubernetes", "Java"],
        "languages": ["Tiếng Anh"],
        "seniority": "middle",
        "total_experience_years": 9.0,
    }


def test_valid_output_passes_schema() -> None:
    """IR đúng schema được coi là hợp lệ."""
    schema = load_schema(find_repo_root().configs / "ir_schema.json")
    text = "Java Developer Alpha JSC Hà Nội Java Spring Boot ReactJS lập trình Python Kubernetes"
    result = validate_output(json.dumps(_ir(), ensure_ascii=False), schema, text + " Tiếng Anh")
    assert result.valid
    assert result.ungrounded == ()


def test_invalid_outputs_are_reported() -> None:
    """Output không phải JSON hoặc thiếu khóa bị báo lỗi."""
    schema = load_schema(find_repo_root().configs / "ir_schema.json")
    assert not validate_output("{not json", schema, "").valid
    broken = _ir()
    del broken["skills"]
    result = validate_output(json.dumps(broken), schema, "")
    assert not result.valid
    assert any("skills" in error for error in result.errors)


def test_grounding_tolerates_pdf_breaks_and_missing_diacritics() -> None:
    """Gạch nối ngắt từ và mất dấu vẫn có căn cứ; giá trị bịa thì không."""
    text = "Kinh nghiem: Spring Boot, Ku-\nbernetes; Ha Noi"
    ir: dict[str, object] = {
        "skills": ["Kubernetes", "Spring Boot", "TensorFlow"],
        "location": "Hà Nội",
    }
    assert ungrounded_values(ir, text) == ("skills=TensorFlow",)


def test_month_index_formats() -> None:
    """Đọc được YYYY-MM, YYYY, present; mốc tương lai bị cắt về tháng nộp."""
    assert month_index("2024-03", SUBMITTED, is_end=False) == 2024 * 12 + 2
    assert month_index("2020", SUBMITTED, is_end=False) == 2020 * 12
    assert month_index("2020", SUBMITTED, is_end=True) == 2020 * 12 + 11
    assert month_index("present", SUBMITTED, is_end=True) == SUBMITTED
    assert month_index("2030-01", SUBMITTED, is_end=True) == SUBMITTED
    assert month_index("tháng 3", SUBMITTED, is_end=False) is None


def test_job_months_counts_both_ends() -> None:
    """Số tháng tính cả tháng đầu và tháng cuối, giống bộ sinh."""
    assert job_months({"start": "2025-01", "end": "2025-12"}, SUBMITTED) == 12
    assert job_months({"start": "2026-01", "end": None}, SUBMITTED) == 6
    assert job_months({"start": "2025-12", "end": "2025-01"}, SUBMITTED) == 0


def test_total_years_does_not_double_count_overlap() -> None:
    """Hai công việc chồng thời gian chỉ tính một lần."""
    jobs: list[dict[str, object]] = [
        {"start": "2024-01", "end": "2024-12"},
        {"start": "2024-07", "end": "2025-06"},
    ]
    assert total_years(jobs, SUBMITTED) == 1.5


def test_split_ir_removes_identity_and_recomputes_years() -> None:
    """Scoring IR không có trường cấm; số năm tính lại từ mốc, không lấy số model báo."""
    normalizer, _ = build_normalizer(find_repo_root().configs, None)
    split = split_ir(_ir(), normalizer, SUBMITTED)
    assert not FORBIDDEN & set(split.scoring)
    assert not FORBIDDEN & set(json.dumps(split.scoring["education"]))
    assert split.scoring["years_total"] == 2.5
    assert split.identity["grad_years"] == [2017]
    skills = split.scoring["skills"]
    assert isinstance(skills, list)
    assert {"java", "spring_boot", "react", "python"} <= set(skills)
    assert split.scoring["learning"] == ["kubernetes"]


def test_system_prompt_is_byte_identical() -> None:
    """Prefix gửi model giống hệt từng byte giữa hai lần render (điều kiện của prefix cache)."""
    repo = find_repo_root()
    schema = load_schema(repo.configs / "ir_schema.json")
    for name in ("extract_v2.txt", "extract_compact_v2.txt"):
        template = (repo.configs / "prompts" / name).read_text(encoding="utf-8")
        first = render_system_prompt(template, schema).encode()
        second = render_system_prompt(template, json.loads(json.dumps(schema))).encode()
        assert first == second
        assert b"{schema}" not in first

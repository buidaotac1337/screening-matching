"""Từ IR thô của SLM sang scoring IR (không danh tính) và dòng identity vault (SPEC §4K).

Số năm kinh nghiệm **không** lấy từ model (model không biết ngày nộp CV và hay cộng sai) mà
tính lại tất định từ mốc thời gian các công việc, mốc "nay" là tháng nộp CV.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from screening_matching.skills.normalizer import NormalizedSkill, SkillNormalizer
from screening_matching.typed_mapping import Mapping

SCORING_IR_VERSION: Final = "scoring-ir-v1"
PRESENT: Final = "present"
_DATE: Final = re.compile(r"^\s*(\d{4})(?:\s*[-/.]\s*(\d{1,2}))?\s*$")
_MONTHS_PER_YEAR: Final = 12
_MAX_MONTH: Final = 12


@dataclass(frozen=True, slots=True)
class SplitIr:
    """IR đã tách.

    Attributes:
        scoring: Scoring IR (lưu ``ir_scoring.ir_json``), không có trường cấm.
        identity: Trường danh tính (lưu ``identity_vault``), chỉ để hiển thị.
    """

    scoring: dict[str, object]
    identity: dict[str, object]


def month_index(value: object, submitted_month: int, *, is_end: bool) -> int | None:
    """Đổi mốc ``YYYY-MM``/``YYYY``/``present`` thành số tháng kể từ năm 0.

    Args:
        value: Mốc thời gian trong IR.
        submitted_month: Tháng nộp CV (dùng cho ``present``).
        is_end: Mốc kết thúc; chỉ có năm thì lấy tháng 12, mốc bắt đầu lấy tháng 1.

    Returns:
        Chỉ số tháng, hoặc ``None`` nếu không đọc được.
    """
    if not isinstance(value, str):
        return None
    if value.strip().casefold() == PRESENT:
        return submitted_month
    match = _DATE.match(value)
    if match is None:
        return None
    month = int(match.group(2)) if match.group(2) else (_MAX_MONTH if is_end else 1)
    if not 1 <= month <= _MAX_MONTH:
        return None
    return min(int(match.group(1)) * _MONTHS_PER_YEAR + month - 1, submitted_month)


def job_months(job: Mapping, submitted_month: int) -> int:
    """Số tháng của một công việc, tính cả tháng đầu và tháng cuối (như bộ sinh).

    Args:
        job: Một phần tử ``experiences``.
        submitted_month: Tháng nộp CV.

    Returns:
        Số tháng, ``0`` nếu thiếu hoặc sai mốc.
    """
    start = month_index(job.get("start"), submitted_month, is_end=False)
    end = month_index(job.get("end"), submitted_month, is_end=True)
    if job.get("end") is None and start is not None:
        end = submitted_month
    if start is None or end is None or end < start:
        return 0
    return end - start + 1


def total_years(jobs: list[Mapping], submitted_month: int) -> float:
    """Tổng số năm làm việc = hợp các khoảng tháng (không cộng trùng), làm tròn 0,1.

    Args:
        jobs: Các công việc.
        submitted_month: Tháng nộp CV.

    Returns:
        Số năm.
    """
    covered: set[int] = set()
    for job in jobs:
        months = job_months(job, submitted_month)
        if months:
            end = month_index(job.get("end"), submitted_month, is_end=True)
            last = submitted_month if end is None else end
            covered.update(range(last - months + 1, last + 1))
    return round(len(covered) / _MONTHS_PER_YEAR, 1)


def split_ir(ir: Mapping, normalizer: SkillNormalizer, submitted_month: int) -> SplitIr:
    """Chuẩn hóa kỹ năng, tính số năm và tách danh tính khỏi phần chấm điểm.

    Args:
        ir: IR thô đã qua kiểm schema.
        normalizer: Bộ chuẩn hóa kỹ năng.
        submitted_month: Tháng nộp CV.

    Returns:
        Scoring IR và trường danh tính.
    """
    jobs = _dicts(ir.get("experiences"))
    raw_skills = _strings(ir.get("skills"))
    raw_learning = _strings(ir.get("learning"))
    job_skills = [_strings(job.get("skills")) for job in jobs]
    every = raw_skills + raw_learning + [item for items in job_skills for item in items]
    lookup = {item.raw: item for item in normalizer.normalize_many(every)}
    skills = _skill_ids([lookup[item] for item in raw_skills + _job_only(job_skills)])
    # Kỹ năng vừa ở "đang học" vừa dùng trong công việc thì tính là đã có.
    learning = [
        sid for sid in _skill_ids([lookup[item] for item in raw_learning]) if sid not in skills
    ]
    scoring: dict[str, object] = {
        "version": SCORING_IR_VERSION,
        "headline": ir.get("headline"),
        "location": ir.get("location"),
        "seniority": ir.get("seniority"),
        "experiences": [
            {
                "title": job.get("title"),
                "months": job_months(job, submitted_month),
                "skills": _skill_ids([lookup[item] for item in skills]),
            }
            for job, skills in zip(jobs, job_skills, strict=True)
        ],
        "education": [
            {"degree": item.get("degree"), "field": item.get("field")}
            for item in _dicts(ir.get("education"))
        ],
        "skills": skills,
        "learning": learning,
        "skills_raw": [_skill_record(lookup[item]) for item in dict.fromkeys(every)],
        "languages": _strings(ir.get("languages")),
        "years_total": total_years(jobs, submitted_month),
        "years_reported": ir.get("total_experience_years"),
    }
    return SplitIr(scoring=scoring, identity=_identity(ir))


def _identity(ir: Mapping) -> dict[str, object]:
    """Trường danh tính và năm tốt nghiệp (chỉ để hiển thị)."""
    identity = ir.get("identity")
    fields = identity if isinstance(identity, dict) else {}
    grad_years = [
        item.get("end_year")
        for item in _dicts(ir.get("education"))
        if isinstance(item.get("end_year"), int)
    ]
    return {
        "full_name": fields.get("full_name"),
        "birth_year": fields.get("birth_year"),
        "email": fields.get("email"),
        "phone": fields.get("phone"),
        "grad_years": grad_years,
    }


def _job_only(job_skills: list[list[str]]) -> list[str]:
    """Kỹ năng chỉ nêu trong công việc (model có thể bỏ sót ở danh sách chung)."""
    return [item for items in job_skills for item in items]


def _skill_ids(items: list[NormalizedSkill]) -> list[str]:
    """Mã chuẩn không trùng, giữ thứ tự; bỏ chuỗi unmapped."""
    return list(dict.fromkeys(item.canonical_id for item in items if item.canonical_id))


def _skill_record(item: NormalizedSkill) -> dict[str, object]:
    """Bản ghi ``raw → canonical_id`` để trace và đếm unmapped."""
    return {"raw": item.raw, "id": item.canonical_id, "method": item.method, "score": item.score}


def _ids(value: object) -> list[str]:
    """Danh sách chuỗi trong một giá trị list."""
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def _strings(value: object) -> list[str]:
    """Chuỗi không rỗng trong một list."""
    return [item.strip() for item in _ids(value) if item.strip()]


def _dicts(value: object) -> list[Mapping]:
    """Phần tử dạng object trong một list."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []

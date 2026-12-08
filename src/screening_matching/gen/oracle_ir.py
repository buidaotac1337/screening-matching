"""IR "oracle": IR thô dựng thẳng từ ground truth, như một bộ trích xuất hoàn hảo (SPEC §4A).

Lớp S không qua SLM; IR oracle đi qua cùng bước chuẩn hóa và tách danh tính như IR trích
xuất, nên matching chạy trên cùng một định dạng ở cả hai lớp. Kỹ năng dùng tên chuẩn trong
``skills_master.csv``, nên bước chuẩn hóa khớp alias 100%.
"""

from __future__ import annotations

from screening_matching.gen.model import CandidateProfile
from screening_matching.skills.taxonomy import SkillTaxonomy

ORACLE_RUN_ID = "oracle"


def oracle_raw_ir(profile: CandidateProfile, taxonomy: SkillTaxonomy) -> dict[str, object]:
    """IR thô (định dạng ``ir_schema.json``) của một hồ sơ.

    Args:
        profile: Hồ sơ ground truth.
        taxonomy: Danh mục kỹ năng (để đổi mã chuẩn sang tên).

    Returns:
        IR thô.
    """
    identity = profile.identity
    jobs = profile.experiences
    return {
        "identity": {
            "full_name": identity.full_name,
            "birth_year": identity.birth_year,
            "email": identity.email,
            "phone": identity.phone,
        },
        "headline": jobs[0].title if jobs else "",
        "location": profile.location,
        "experiences": [
            {
                "title": job.title,
                "company": job.company,
                "start": job.start,
                "end": job.end or "present",
                "skills": [taxonomy.name(sid) for sid in job.skills],
            }
            for job in jobs
        ],
        "education": [
            {
                "degree": item.degree,
                "field": item.field,
                "school": item.school,
                "end_year": item.end_year,
            }
            for item in profile.education
        ],
        "skills": [taxonomy.name(sid) for sid in profile.skills],
        "learning": [taxonomy.name(sid) for sid in profile.wish_to_learn],
        "languages": list(profile.languages),
        "seniority": profile.seniority,
        "total_experience_years": profile.total_experience_years,
    }

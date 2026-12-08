"""Kiểm tra công thức nhãn liên quan 0–3 trên hồ sơ dựng tay."""

from __future__ import annotations

from screening_matching.gen.model import CandidateProfile, Experience, Identity, JobRequirement
from screening_matching.gen.relevance import FeatureBuilder, label_jd

FAMILIES = ("backend_java", "frontend")
SKILLS = ("java", "spring_boot", "kafka", "redis", "react")
LOCATIONS = ("Hà Nội", "TP. Hồ Chí Minh", "Remote")
JOB = JobRequirement(
    jd_id="jd-0001",
    lang="vi",
    family="backend_java",
    title="Senior Java",
    seniority="senior",
    must_have=("java", "spring_boot"),
    nice_to_have=("kafka", "redis"),
    min_years=5,
    location="Hà Nội",
    remote_ok=False,
    cap=2,
    status="open",
    posted_at="2026-11-20T00:00:00Z",
)


def _profile(
    cv_id: str,
    skills: tuple[str, ...],
    *,
    family: str = "backend_java",
    seniority: str = "senior",
    location: str = "Hà Nội",
) -> CandidateProfile:
    """Hồ sơ Java 6 năm (mặc định senior ở Hà Nội)."""
    job = Experience("backend_java", "senior", "Dev", "Co", "2020-01", None, 72, skills)
    return CandidateProfile(
        cv_id=cv_id,
        layer="s",
        lang="vi",
        family=family,
        seniority=seniority,
        location=location,
        submitted_at="2026-11-01T00:00:00Z",
        identity=Identity("A", "male", 1990, "a@example.com", "0900000000", "Hà Nội"),
        experiences=(job,),
        education=(),
        skills=skills,
        wish_to_learn=(),
        languages=(),
        total_experience_years=6.0,
    )


def _labels(*profiles: CandidateProfile) -> list[int]:
    """Nhãn của các hồ sơ với ``JOB``."""
    builder = FeatureBuilder(SKILLS, FAMILIES, LOCATIONS)
    for profile in profiles:
        builder.add(profile)
    return [int(value) for value in label_jd(builder.build(), JOB, builder)]


def test_perfect_match_is_three() -> None:
    """Đủ must-have, đúng cấp bậc, đủ năm, phủ nice-to-have, đúng địa điểm → 3."""
    assert _labels(_profile("a", ("java", "spring_boot", "kafka", "redis"))) == [3]


def test_wrong_location_drops_to_two() -> None:
    """Sai địa điểm (JD không nhận remote) chỉ còn 2."""
    profile = _profile("a", ("java", "spring_boot", "kafka", "redis"), location="TP. Hồ Chí Minh")
    assert _labels(profile) == [2]


def test_missing_must_have_caps_at_one() -> None:
    """Thiếu một must-have nhưng cùng nhóm vai trò và có ≥ 50% must-have → 1."""
    assert _labels(_profile("a", ("java", "kafka", "redis"))) == [1]


def test_seniority_gap_of_two_caps_at_one() -> None:
    """Đủ kỹ năng nhưng lệch hai cấp bậc → 1."""
    profile = _profile("a", ("java", "spring_boot", "kafka", "redis"), seniority="junior")
    assert _labels(profile) == [1]


def test_other_family_without_must_have_is_zero() -> None:
    """Nhóm vai trò khác, không có must-have → 0."""
    profile = _profile("a", ("react",), family="frontend")
    assert _labels(profile) == [0]

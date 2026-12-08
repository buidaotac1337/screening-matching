"""Hồ sơ ứng viên và yêu cầu JD có cấu trúc: ground truth của dữ liệu tổng hợp (SPEC §4A)."""

from __future__ import annotations

from dataclasses import asdict, dataclass

from screening_matching.typed_mapping import (
    Mapping,
    as_mapping,
    get_float,
    get_int,
    get_list,
    get_str,
    get_table,
)


@dataclass(frozen=True, slots=True)
class Identity:
    """Danh tính (chỉ để hiển thị; không bao giờ vào điểm số, SPEC §4K).

    Attributes:
        full_name: Họ tên.
        gender: ``male`` hoặc ``female``.
        birth_year: Năm sinh.
        email: Email ở tên miền ví dụ.
        phone: Số điện thoại tổng hợp.
        address: Địa chỉ nhà (quận, thành phố).
    """

    full_name: str
    gender: str
    birth_year: int
    email: str
    phone: str
    address: str


@dataclass(frozen=True, slots=True)
class Experience:
    """Một công việc.

    Attributes:
        family: Nhóm vai trò của công việc (để tính số năm kinh nghiệm liên quan).
        seniority: Cấp bậc khi làm công việc này.
        title: Chức danh hiển thị.
        company: Tên công ty.
        start: Tháng bắt đầu, ``YYYY-MM``.
        end: Tháng kết thúc, ``YYYY-MM``; ``None`` nếu đang làm.
        months: Số tháng làm việc.
        skills: Mã chuẩn của kỹ năng dùng trong công việc.
    """

    family: str
    seniority: str
    title: str
    company: str
    start: str
    end: str | None
    months: int
    skills: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Education:
    """Một bằng cấp.

    Attributes:
        degree: Giá trị enum của IR (``bachelor``, ``engineer``...).
        field: Ngành.
        school: Tên trường.
        end_year: Năm tốt nghiệp (trường cấm khi chấm điểm, SPEC §4K).
    """

    degree: str
    field: str
    school: str
    end_year: int


@dataclass(frozen=True, slots=True)
class CandidateProfile:
    """Hồ sơ ứng viên đầy đủ.

    Attributes:
        cv_id: Mã giả danh.
        layer: ``s`` (text template) hoặc ``t`` (PDF/DOCX).
        lang: Ngôn ngữ CV (``vi``/``en``).
        family: Nhóm vai trò hiện tại.
        seniority: Cấp bậc hiện tại.
        location: Nơi làm việc mong muốn (được dùng khi chấm).
        submitted_at: Thời điểm nộp, ISO-8601 UTC.
        identity: Danh tính.
        experiences: Công việc, mới nhất trước.
        education: Bằng cấp.
        skills: Kỹ năng thật (mã chuẩn), gồm mọi kỹ năng trong ``experiences``.
        wish_to_learn: Kỹ năng chỉ nằm ở mục "đang tìm hiểu" (không tính là có).
        languages: Ngoại ngữ, dạng chuỗi hiển thị.
        total_experience_years: Tổng số năm kinh nghiệm (từ mốc thời gian, làm tròn 0,1).
    """

    cv_id: str
    layer: str
    lang: str
    family: str
    seniority: str
    location: str
    submitted_at: str
    identity: Identity
    experiences: tuple[Experience, ...]
    education: tuple[Education, ...]
    skills: tuple[str, ...]
    wish_to_learn: tuple[str, ...]
    languages: tuple[str, ...]
    total_experience_years: float

    def years_by_family(self) -> dict[str, float]:
        """Số năm kinh nghiệm theo từng nhóm vai trò.

        Returns:
            Nhóm → số năm.
        """
        years: dict[str, float] = {}
        for job in self.experiences:
            years[job.family] = years.get(job.family, 0.0) + job.months / 12
        return years

    def to_dict(self) -> dict[str, object]:
        """Dạng dict để lưu JSON vào ``gt_cv_profile``.

        Returns:
            Dict tuần tự hóa được.
        """
        return asdict(self)


@dataclass(frozen=True, slots=True)
class JobRequirement:
    """Yêu cầu có cấu trúc của một JD.

    Attributes:
        jd_id: Mã JD.
        lang: Ngôn ngữ JD.
        family: Nhóm vai trò.
        title: Chức danh.
        seniority: Cấp bậc cần tuyển.
        must_have: Kỹ năng bắt buộc (mã chuẩn).
        nice_to_have: Kỹ năng ưu tiên.
        min_years: Số năm kinh nghiệm liên quan tối thiểu.
        location: Địa điểm.
        remote_ok: Có nhận làm từ xa không.
        cap: Số suất tuyển ``cap_j``.
        status: ``open`` hoặc ``closed``.
        posted_at: Ngày đăng, ISO-8601 UTC.
    """

    jd_id: str
    lang: str
    family: str
    title: str
    seniority: str
    must_have: tuple[str, ...]
    nice_to_have: tuple[str, ...]
    min_years: int
    location: str
    remote_ok: bool
    cap: int
    status: str
    posted_at: str

    def to_dict(self) -> dict[str, object]:
        """Dạng dict để lưu JSON.

        Returns:
            Dict tuần tự hóa được.
        """
        return asdict(self)


def profile_from_dict(data: Mapping) -> CandidateProfile:
    """Dựng lại hồ sơ từ JSON đã lưu trong ``gt_cv_profile`` (ngược với ``to_dict``).

    Args:
        data: Dict đọc từ ``profile_json``.

    Returns:
        Hồ sơ.
    """
    who = get_table(data, "identity")
    return CandidateProfile(
        cv_id=get_str(data, "cv_id"),
        layer=get_str(data, "layer"),
        lang=get_str(data, "lang"),
        family=get_str(data, "family"),
        seniority=get_str(data, "seniority"),
        location=get_str(data, "location"),
        submitted_at=get_str(data, "submitted_at"),
        identity=Identity(
            full_name=get_str(who, "full_name"),
            gender=get_str(who, "gender"),
            birth_year=get_int(who, "birth_year"),
            email=get_str(who, "email"),
            phone=get_str(who, "phone"),
            address=get_str(who, "address"),
        ),
        experiences=tuple(_experience(item) for item in _tables(data, "experiences")),
        education=tuple(
            Education(
                degree=get_str(item, "degree"),
                field=get_str(item, "field"),
                school=get_str(item, "school"),
                end_year=get_int(item, "end_year"),
            )
            for item in _tables(data, "education")
        ),
        skills=_strings(data, "skills"),
        wish_to_learn=_strings(data, "wish_to_learn"),
        languages=_strings(data, "languages"),
        total_experience_years=get_float(data, "total_experience_years"),
    )


def _experience(item: Mapping) -> Experience:
    """Dựng một công việc từ dict."""
    end = item.get("end")
    return Experience(
        family=get_str(item, "family"),
        seniority=get_str(item, "seniority"),
        title=get_str(item, "title"),
        company=get_str(item, "company"),
        start=get_str(item, "start"),
        end=end if isinstance(end, str) else None,
        months=get_int(item, "months"),
        skills=_strings(item, "skills"),
    )


def _tables(data: Mapping, key: str) -> list[Mapping]:
    """Phần tử object của một list."""
    return [as_mapping(item, key) for item in get_list(data, key)]


def _strings(data: Mapping, key: str) -> tuple[str, ...]:
    """Phần tử chuỗi của một list."""
    return tuple(str(item) for item in get_list(data, key))

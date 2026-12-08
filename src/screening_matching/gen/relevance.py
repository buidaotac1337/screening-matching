"""Nhãn liên quan 0–3 cho cặp (CV, JD), tính từ ground truth (SPEC §4A).

Công thức (mọi kỹ năng tính trên kỹ năng thật, không tính mục "đang tìm hiểu"):

- **3**: đủ must-have, đúng cấp bậc, đủ số năm liên quan, phủ ≥ 50% nice-to-have, địa điểm hợp.
- **2**: đủ must-have, lệch tối đa 1 cấp bậc, số năm liên quan ≥ 75% yêu cầu.
- **1**: đủ must-have nhưng không đạt mức 2; hoặc cùng nhóm vai trò và có ≥ 50% must-have.
- **0**: còn lại.

Tính bằng ma trận thưa CV × kỹ năng để chạy được trên 400k CV × 50 JD.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

import numpy as np
import numpy.typing as npt
from scipy import sparse

from screening_matching.gen.model import CandidateProfile, JobRequirement
from screening_matching.gen.settings import SENIORITIES

TOP_NICE_COVERAGE: Final = 0.5
GOOD_YEARS_RATIO: Final = 0.75
PARTIAL_MUST_COVERAGE: Final = 0.5
GOOD_SENIORITY_GAP: Final = 1

type IntArray = npt.NDArray[np.int16]
type FloatArray = npt.NDArray[np.float32]


@dataclass(frozen=True, slots=True)
class CvFeatures:
    """Đặc trưng của mọi CV dưới dạng mảng.

    Attributes:
        cv_ids: Mã CV theo thứ tự hàng.
        skills: Ma trận thưa CV × kỹ năng (1 nếu có kỹ năng thật).
        years: Số năm kinh nghiệm theo nhóm vai trò, CV × nhóm.
        family: Chỉ số nhóm vai trò hiện tại.
        level: Chỉ số cấp bậc.
        location: Chỉ số nơi làm việc mong muốn.
    """

    cv_ids: list[str]
    skills: sparse.csr_matrix
    years: FloatArray
    family: IntArray
    level: IntArray
    location: IntArray


@dataclass(slots=True)
class FeatureBuilder:
    """Gom đặc trưng từng hồ sơ rồi dựng ``CvFeatures`` một lần.

    Attributes:
        skill_ids: Thứ tự cột kỹ năng.
        family_ids: Thứ tự cột nhóm vai trò.
        locations: Thứ tự địa điểm.
    """

    skill_ids: tuple[str, ...]
    family_ids: tuple[str, ...]
    locations: tuple[str, ...]
    _cv_ids: list[str] = field(default_factory=list)
    _rows: list[int] = field(default_factory=list)
    _cols: list[int] = field(default_factory=list)
    _years: list[list[float]] = field(default_factory=list)
    _scalars: list[tuple[int, int, int]] = field(default_factory=list)
    _skill_col: dict[str, int] = field(init=False)
    _family_col: dict[str, int] = field(init=False)
    _location_col: dict[str, int] = field(init=False)

    def __post_init__(self) -> None:
        """Lập bảng tra chỉ số cột (tránh ``tuple.index`` trên 400k hồ sơ)."""
        self._skill_col = {skill: i for i, skill in enumerate(self.skill_ids)}
        self._family_col = {family: i for i, family in enumerate(self.family_ids)}
        self._location_col = {location: i for i, location in enumerate(self.locations)}

    def add(self, profile: CandidateProfile) -> None:
        """Thêm một hồ sơ.

        Args:
            profile: Hồ sơ ground truth.
        """
        row = len(self._cv_ids)
        self._cv_ids.append(profile.cv_id)
        for skill in profile.skills:
            self._rows.append(row)
            self._cols.append(self._skill_col[skill])
        by_family = profile.years_by_family()
        self._years.append([by_family.get(family, 0.0) for family in self.family_ids])
        self._scalars.append(
            (
                self._family_col[profile.family],
                SENIORITIES.index(profile.seniority),
                self._location_col[profile.location],
            )
        )

    def build(self) -> CvFeatures:
        """Dựng mảng đặc trưng.

        Returns:
            Đặc trưng của mọi hồ sơ đã thêm.
        """
        shape = (len(self._cv_ids), len(self.skill_ids))
        data = np.ones(len(self._rows), dtype=np.float32)
        matrix = sparse.csr_matrix((data, (self._rows, self._cols)), shape=shape)
        scalars = np.array(self._scalars, dtype=np.int16).reshape(-1, 3)
        return CvFeatures(
            cv_ids=list(self._cv_ids),
            skills=matrix,
            years=np.array(self._years, dtype=np.float32).reshape(-1, len(self.family_ids)),
            family=scalars[:, 0],
            level=scalars[:, 1],
            location=scalars[:, 2],
        )


def label_jd(features: CvFeatures, job: JobRequirement, builder: FeatureBuilder) -> IntArray:
    """Nhãn liên quan của mọi CV với một JD.

    Args:
        features: Đặc trưng CV.
        job: JD.
        builder: Bộ dựng đặc trưng (để tra chỉ số cột).

    Returns:
        Mảng nhãn 0–3, cùng thứ tự với ``features.cv_ids``.
    """
    must = _coverage(features, builder, job.must_have)
    nice = _coverage(features, builder, job.nice_to_have) if job.nice_to_have else None
    family_index = builder.family_ids.index(job.family)
    years = features.years[:, family_index]
    gap = np.abs(features.level - SENIORITIES.index(job.seniority))
    full = must >= 1.0 - 1e-6
    location_ok = (features.location == builder.locations.index(job.location)) | job.remote_ok
    nice_ok = nice >= TOP_NICE_COVERAGE if nice is not None else np.ones_like(full)
    top = full & (gap == 0) & (years >= job.min_years) & nice_ok & location_ok
    good = full & (gap <= GOOD_SENIORITY_GAP) & (years >= GOOD_YEARS_RATIO * job.min_years)
    same_family = features.family == family_index
    weak = full | ((must >= PARTIAL_MUST_COVERAGE) & same_family)
    labels = np.zeros(len(features.cv_ids), dtype=np.int16)
    labels[weak] = 1
    labels[good] = 2
    labels[top] = 3
    return labels


def _coverage(features: CvFeatures, builder: FeatureBuilder, skills: tuple[str, ...]) -> FloatArray:
    """Tỷ lệ kỹ năng trong ``skills`` mà mỗi CV có."""
    columns = [builder.skill_ids.index(skill) for skill in skills]
    counts = np.asarray(features.skills[:, columns].sum(axis=1)).ravel()
    return (counts / len(columns)).astype(np.float32)

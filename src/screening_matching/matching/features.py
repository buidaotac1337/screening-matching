"""Nạp scoring IR và yêu cầu JD thành ma trận thưa để chấm T2 bằng phép nhân ma trận (B8).

Chỉ đọc ``ir_scoring`` và ``jd_requirements``: không bảng danh tính, không ground truth.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt
from scipy import sparse

from screening_matching.text.vietnamese import strip_diacritics
from screening_matching.typed_mapping import Mapping

SENIORITY_LEVELS: Final = ("intern", "fresher", "junior", "middle", "senior", "lead", "manager")
UNKNOWN: Final = -1
_NOT_ALNUM: Final = re.compile(r"[\W_]+")

type FloatArray = npt.NDArray[np.float32]
type IntArray = npt.NDArray[np.int32]
type BoolArray = npt.NDArray[np.bool_]


def location_key(value: object, aliases: dict[str, str]) -> str | None:
    """Khóa chuẩn của một địa điểm ("TP. Hồ Chí Minh", "HCM" → ``tphochiminh``).

    Args:
        value: Chuỗi địa điểm trong IR hoặc JD.
        aliases: Cách viết → khóa chuẩn.

    Returns:
        Khóa chuẩn, hoặc ``None`` nếu không nhận ra.
    """
    if not isinstance(value, str):
        return None
    squashed = _NOT_ALNUM.sub("", strip_diacritics(value).casefold())
    return aliases.get(squashed, squashed or None)


def seniority_level(value: object) -> int:
    """Chỉ số cấp bậc, ``UNKNOWN`` nếu không rõ."""
    return SENIORITY_LEVELS.index(value) if value in SENIORITY_LEVELS else UNKNOWN


@dataclass(frozen=True, slots=True)
class CvMatrix:
    """Đặc trưng của một tập CV.

    Attributes:
        doc_ids: Mã CV theo hàng.
        skills: CV × kỹ năng (0/1).
        jobs: Công việc × kỹ năng (0/1).
        job_months: Số tháng của từng công việc.
        cv_jobs: CV × công việc (0/1), để cộng số tháng về CV.
        seniority: Chỉ số cấp bậc.
        location: Chỉ số địa điểm (``UNKNOWN`` nếu không rõ).
    """

    doc_ids: list[str]
    skills: sparse.csr_matrix
    jobs: sparse.csr_matrix
    job_months: FloatArray
    cv_jobs: sparse.csr_matrix
    seniority: IntArray
    location: IntArray


@dataclass(frozen=True, slots=True)
class JdMatrix:
    """Yêu cầu của một tập JD.

    Attributes:
        jd_ids: Mã JD theo cột.
        must: Kỹ năng × JD (0/1).
        nice: Kỹ năng × JD (0/1).
        min_years: Số năm liên quan tối thiểu.
        seniority: Cấp bậc cần tuyển.
        location: Chỉ số địa điểm.
        remote_ok: JD nhận làm từ xa.
        requirements: Yêu cầu gốc theo JD (để dựng evidence).
    """

    jd_ids: list[str]
    must: sparse.csc_matrix
    nice: sparse.csc_matrix
    min_years: FloatArray
    seniority: IntArray
    location: IntArray
    remote_ok: BoolArray
    requirements: dict[str, Mapping]


@dataclass(slots=True)
class Vocabulary:
    """Chỉ số cột cho kỹ năng và địa điểm (dùng chung giữa CV và JD).

    Attributes:
        skills: Mã kỹ năng → cột.
        locations: Khóa địa điểm → chỉ số.
        aliases: Cách viết địa điểm → khóa chuẩn.
    """

    skills: dict[str, int]
    locations: dict[str, int]
    aliases: dict[str, str]

    def location(self, value: object) -> int:
        """Chỉ số địa điểm, thêm mới nếu chưa có."""
        key = location_key(value, self.aliases)
        if key is None:
            return UNKNOWN
        return self.locations.setdefault(key, len(self.locations))


def build_cv_matrix(rows: Iterable[tuple[str, str]], vocab: Vocabulary) -> CvMatrix:
    """Dựng ma trận CV từ các dòng ``(doc_id, ir_json)``.

    Args:
        rows: Dòng ``ir_scoring``.
        vocab: Từ vựng kỹ năng/địa điểm.

    Returns:
        Ma trận đặc trưng.
    """
    doc_ids: list[str] = []
    skill_cells: tuple[list[int], list[int]] = ([], [])
    job_cells: tuple[list[int], list[int]] = ([], [])
    cv_of_job: list[int] = []
    months: list[float] = []
    seniority: list[int] = []
    location: list[int] = []
    for row, (doc_id, ir_json) in enumerate(rows):
        ir = json.loads(ir_json)
        doc_ids.append(doc_id)
        for col in _columns(ir.get("skills"), vocab.skills):
            skill_cells[0].append(row)
            skill_cells[1].append(col)
        for job in ir.get("experiences") or []:
            job_row = len(months)
            months.append(float(job.get("months") or 0))
            cv_of_job.append(row)
            for col in _columns(job.get("skills"), vocab.skills):
                job_cells[0].append(job_row)
                job_cells[1].append(col)
        seniority.append(seniority_level(ir.get("seniority")))
        location.append(vocab.location(ir.get("location")))
    n_cv, n_job, n_skill = len(doc_ids), len(months), len(vocab.skills)
    return CvMatrix(
        doc_ids=doc_ids,
        skills=_binary(skill_cells, (n_cv, n_skill)),
        jobs=_binary(job_cells, (n_job, n_skill)),
        job_months=np.asarray(months, dtype=np.float32),
        cv_jobs=_binary((cv_of_job, list(range(n_job))), (n_cv, n_job)),
        seniority=np.asarray(seniority, dtype=np.int32),
        location=np.asarray(location, dtype=np.int32),
    )


def build_jd_matrix(requirements: dict[str, Mapping], vocab: Vocabulary) -> JdMatrix:
    """Dựng ma trận JD từ ``req_json`` đã đọc.

    Args:
        requirements: Mã JD → yêu cầu.
        vocab: Từ vựng kỹ năng/địa điểm.

    Returns:
        Ma trận yêu cầu.
    """
    jd_ids = sorted(requirements)
    must: tuple[list[int], list[int]] = ([], [])
    nice: tuple[list[int], list[int]] = ([], [])
    for col, jd_id in enumerate(jd_ids):
        req = requirements[jd_id]
        for target, key in ((must, "must_have"), (nice, "nice_to_have")):
            for row in _columns(req.get(key), vocab.skills):
                target[0].append(row)
                target[1].append(col)
    shape = (len(vocab.skills), len(jd_ids))
    reqs = [requirements[jd_id] for jd_id in jd_ids]
    return JdMatrix(
        jd_ids=jd_ids,
        must=_binary(must, shape).tocsc(),
        nice=_binary(nice, shape).tocsc(),
        min_years=np.asarray([float(str(r.get("min_years", 0))) for r in reqs], dtype=np.float32),
        seniority=np.asarray([seniority_level(r.get("seniority")) for r in reqs], dtype=np.int32),
        location=np.asarray([vocab.location(r.get("location")) for r in reqs], dtype=np.int32),
        remote_ok=np.asarray([bool(r.get("remote_ok")) for r in reqs], dtype=np.bool_),
        requirements=requirements,
    )


def load_open_jds(conn: sqlite3.Connection, jd_ids: list[str] | None = None) -> dict[str, Mapping]:
    """Yêu cầu của các JD đang mở (hoặc của đúng các JD được chỉ định).

    Args:
        conn: Kết nối.
        jd_ids: Mã JD cần đọc; ``None`` = mọi JD đang mở.

    Returns:
        Mã JD → yêu cầu.
    """
    if jd_ids is None:
        rows = conn.execute("SELECT jd_id, req_json FROM jd_requirements WHERE status = 'open'")
    else:
        rows = conn.execute(
            "SELECT jd_id, req_json FROM jd_requirements"
            " WHERE jd_id IN (SELECT value FROM json_each(?))",
            (json.dumps(jd_ids),),
        )
    return {row[0]: json.loads(row[1]) for row in rows}


def skill_list(req: Mapping, key: str) -> list[str]:
    """Danh sách mã kỹ năng trong một trường của yêu cầu JD.

    Args:
        req: Yêu cầu JD.
        key: ``must_have`` hoặc ``nice_to_have``.

    Returns:
        Mã kỹ năng (rỗng nếu thiếu).
    """
    items = req.get(key)
    return [str(item) for item in items] if isinstance(items, list) else []


def _columns(values: object, index: dict[str, int]) -> list[int]:
    """Cột của các mã kỹ năng có trong từ vựng (không trùng)."""
    if not isinstance(values, list):
        return []
    return sorted({index[v] for v in values if isinstance(v, str) and v in index})


def _binary(cells: tuple[list[int], list[int]], shape: tuple[int, int]) -> sparse.csr_matrix:
    """Ma trận thưa 0/1 từ danh sách ô."""
    data = np.ones(len(cells[0]), dtype=np.float32)
    return sparse.csr_matrix((data, cells), shape=shape, dtype=np.float32)

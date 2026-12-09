"""Đọc ``configs/matching.toml`` và ``configs/scoring_weights.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.repro.hashing import sha256_file
from screening_matching.typed_mapping import (
    get_float,
    get_int,
    get_list,
    get_str,
    get_table,
)


@dataclass(frozen=True, slots=True)
class FunnelConfig:
    """Tham số phễu (SPEC §2.1, §2.3).

    Attributes:
        as_of: Mốc "hiện tại" của dữ liệu tổng hợp.
        window_months: Cửa sổ T0.
        t1_top_k: Số CV T1 lấy mỗi JD.
        t2_scope: ``window`` hoặc ``t1``.
        store_k: Số dòng ``match_topk`` mỗi JD.
        display_k: Số dòng hiển thị mặc định.
        lazy_cap_per_jd: Số CV chưa trích xuất tối đa đưa vào hàng đợi lazy mỗi JD.
    """

    as_of: datetime
    window_months: int
    t1_top_k: int
    t2_scope: str
    store_k: int
    display_k: int
    lazy_cap_per_jd: int


@dataclass(frozen=True, slots=True)
class FtsConfig:
    """Cách tách CV trước khi index (B7).

    Attributes:
        skip_sections: Từ khóa tiêu đề của mục không index.
        heading_words: Từ khóa nhận diện tiêu đề mục.
        heading_max_words: Số từ tối đa của một dòng tiêu đề.
    """

    skip_sections: tuple[str, ...]
    heading_words: tuple[str, ...]
    heading_max_words: int


@dataclass(frozen=True, slots=True)
class AssignmentConfig:
    """Tham số M–N (SPEC §4E).

    Attributes:
        max_jobs_per_cv: Số vị trí tối đa mỗi ứng viên.
        min_score: Ngưỡng điểm để cặp vào đồ thị.
        score_scale: Hệ số đổi điểm sang số nguyên.
        cp_sat_time_limit_s: Giới hạn thời gian CP-SAT.
        min_per_jd: Số người tối thiểu mỗi JD (0 = tắt); chỉ CP-SAT giải được.
        cap_override: Sức chứa dùng cho mọi JD thay cho ``cap`` của JD (thanh trượt ở UI).
    """

    max_jobs_per_cv: int
    min_score: float
    score_scale: int
    cp_sat_time_limit_s: float
    min_per_jd: int = 0
    cap_override: int | None = None


@dataclass(frozen=True, slots=True)
class Weights:
    """Trọng số heuristic T2.

    Attributes:
        version: Nhãn phiên bản.
        sha256: sha256 file trọng số (thành phần ``match_key``).
        must_have: Trọng số độ phủ must-have.
        nice_to_have: Trọng số độ phủ nice-to-have.
        years: Trọng số số năm liên quan.
        seniority: Trọng số khớp cấp bậc.
        location: Trọng số địa điểm.
        gate_mode: ``zero`` hoặc ``penalty``.
        penalty_per_missing: Hệ số trừ cho mỗi must-have thiếu.
        floor_years: Mẫu số tối thiểu khi JD không yêu cầu số năm.
        step_penalty: Điểm trừ mỗi bậc lệch cấp.
        unknown_score: Điểm cấp bậc khi CV không rõ cấp.
    """

    version: str
    sha256: str
    must_have: float
    nice_to_have: float
    years: float
    seniority: float
    location: float
    gate_mode: str
    penalty_per_missing: float
    floor_years: float
    step_penalty: float
    unknown_score: float


@dataclass(frozen=True, slots=True)
class MatchingConfig:
    """Toàn bộ cấu hình matching.

    Attributes:
        funnel: Phễu.
        fts: Index FTS.
        locations: Cách viết địa điểm → khóa chuẩn.
        assignment: M–N.
        weights: Trọng số.
    """

    funnel: FunnelConfig
    fts: FtsConfig
    locations: dict[str, str]
    assignment: AssignmentConfig
    weights: Weights


def load_matching_config(configs: Path) -> MatchingConfig:
    """Đọc cấu hình matching và trọng số.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Cấu hình.

    Raises:
        ConfigError: Nếu giá trị không hợp lệ.
    """
    root = read_toml(configs / "matching.toml")
    funnel, fts = get_table(root, "funnel"), get_table(root, "fts")
    assignment = get_table(root, "assignment")
    scope = get_str(funnel, "t2_scope")
    if scope not in {"window", "t1"}:
        msg = f"t2_scope phải là 'window' hoặc 't1', nhận '{scope}'"
        raise ConfigError(msg)
    aliases: dict[str, str] = {}
    locations = get_table(root, "locations")
    for key in locations:
        aliases[key] = key
        aliases.update({str(form): key for form in get_list(locations, key)})
    return MatchingConfig(
        funnel=FunnelConfig(
            as_of=datetime.fromisoformat(get_str(funnel, "as_of")),
            window_months=get_int(funnel, "window_months"),
            t1_top_k=get_int(funnel, "t1_top_k"),
            t2_scope=scope,
            store_k=get_int(funnel, "store_k"),
            display_k=get_int(funnel, "display_k"),
            lazy_cap_per_jd=get_int(funnel, "lazy_cap_per_jd"),
        ),
        fts=FtsConfig(
            skip_sections=_strings(get_list(fts, "skip_sections")),
            heading_words=_strings(get_list(fts, "heading_words")),
            heading_max_words=get_int(fts, "heading_max_words"),
        ),
        locations=aliases,
        assignment=AssignmentConfig(
            max_jobs_per_cv=get_int(assignment, "max_jobs_per_cv"),
            min_score=get_float(assignment, "min_score"),
            score_scale=get_int(assignment, "score_scale"),
            cp_sat_time_limit_s=get_float(assignment, "cp_sat_time_limit_s"),
            min_per_jd=get_int(assignment, "min_per_jd"),
        ),
        weights=load_weights(configs / "scoring_weights.toml"),
    )


def load_weights(path: Path) -> Weights:
    """Đọc ``scoring_weights.toml``.

    Args:
        path: File trọng số.

    Returns:
        Trọng số.

    Raises:
        ConfigError: Nếu tổng trọng số khác 1 hoặc chế độ cổng không hợp lệ.
    """
    root = read_toml(path)
    weights, gate = get_table(root, "weights"), get_table(root, "gate")
    years, seniority = get_table(root, "years"), get_table(root, "seniority")
    parts = {name: get_float(weights, name) for name in weights}
    if abs(sum(parts.values()) - 1.0) > 1e-6:  # noqa: PLR2004 — dung sai làm tròn
        msg = f"tổng trọng số phải bằng 1, nhận {sum(parts.values())}"
        raise ConfigError(msg)
    mode = get_str(gate, "mode")
    if mode not in {"zero", "penalty"}:
        msg = f"gate.mode phải là 'zero' hoặc 'penalty', nhận '{mode}'"
        raise ConfigError(msg)
    return Weights(
        version=get_str(root, "version"),
        sha256=sha256_file(path),
        must_have=parts["must_have"],
        nice_to_have=parts["nice_to_have"],
        years=parts["years"],
        seniority=parts["seniority"],
        location=parts["location"],
        gate_mode=mode,
        penalty_per_missing=get_float(gate, "penalty_per_missing"),
        floor_years=get_float(years, "floor_years"),
        step_penalty=get_float(seniority, "step_penalty"),
        unknown_score=get_float(seniority, "unknown_score"),
    )


def _strings(values: list[object]) -> tuple[str, ...]:
    """Ép phần tử list về chuỗi."""
    return tuple(str(value) for value in values)

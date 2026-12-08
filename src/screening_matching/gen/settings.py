"""Đọc ``configs/generator.toml`` thành dataclass có kiểu (SPEC §4A)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.typed_mapping import (
    Mapping,
    get_float,
    get_int,
    get_int_list,
    get_list,
    get_str,
    get_str_list,
    get_table,
)

# Thứ tự cấp bậc quyết định khoảng cách cấp bậc khi gán nhãn liên quan.
SENIORITIES: Final = ("intern", "fresher", "junior", "middle", "senior", "lead", "manager")


@dataclass(frozen=True, slots=True)
class ScaleSettings:
    """Quy mô dữ liệu."""

    s_layer_cvs: int
    levels: tuple[int, ...]
    t_layer_cvs: int
    open_jds: int
    closed_jds: int
    hard_negatives_per_kind: int


@dataclass(frozen=True, slots=True)
class PopulationSettings:
    """Phân phối của kho ứng viên."""

    vi_fraction: float
    recent_fraction: float
    recent_months: int
    archive_start_year: int
    career_switch_rate: float
    optional_skills_min: int
    optional_skills_max: int
    core_skill_keep: float
    wish_to_learn_max: int
    seniority_weights: dict[str, float]
    location_weights: dict[str, float]
    degree_weights: dict[str, float]
    years_by_seniority: dict[str, tuple[float, float]]


@dataclass(frozen=True, slots=True)
class JdSettings:
    """Phân phối của JD."""

    cap_min: int
    cap_max: int
    must_min: int
    must_max: int
    nice_min: int
    nice_max: int
    remote_ok_rate: float
    open_posted_within_days: int
    seniority_weights: dict[str, float]
    min_years: dict[str, int]


@dataclass(frozen=True, slots=True)
class LengthSettings:
    """Phân phối độ dài CV theo token (log-normal)."""

    median_tokens: int
    sigma: float
    min_tokens: int
    max_tokens: int
    tokens_per_word_vi: float
    tokens_per_word_en: float


@dataclass(frozen=True, slots=True)
class NoiseSettings:
    """Xác suất của từng loại nhiễu, mỗi CV."""

    skill_alias: float
    heldout_alias: float
    date_format_mix: float
    missing_field: float
    section_shuffle: float
    code_mix_vi: float
    no_diacritics_vi: float
    nfd_vi: float
    tcvn3_vi: float


@dataclass(frozen=True, slots=True)
class DocSettings:
    """Render PDF/DOCX của lớp T."""

    templates: tuple[str, ...]
    font_regular: str
    font_bold: str


@dataclass(frozen=True, slots=True)
class GeneratorSettings:
    """Toàn bộ tham số bộ sinh."""

    seed: int
    as_of: date
    scale: ScaleSettings
    population: PopulationSettings
    jd: JdSettings
    length: LengthSettings
    noise: NoiseSettings
    docs: DocSettings


def load_settings(path: Path) -> GeneratorSettings:
    """Đọc và kiểm tra ``generator.toml``.

    Args:
        path: Đường dẫn file.

    Returns:
        Tham số bộ sinh.

    Raises:
        ConfigError: Nếu thiếu khóa, sai kiểu hoặc trọng số cấp bậc không khớp ``SENIORITIES``.
    """
    root = read_toml(path)
    population = get_table(root, "population")
    seniority_weights = _weights(get_table(population, "seniority_weights"))
    if set(seniority_weights) != set(SENIORITIES):
        msg = f"seniority_weights phải có đủ {SENIORITIES}"
        raise ConfigError(msg)
    return GeneratorSettings(
        seed=get_int(root, "seed"),
        as_of=date.fromisoformat(get_str(root, "as_of")),
        scale=_scale(get_table(root, "scale")),
        population=_population(population, seniority_weights),
        jd=_jd(get_table(root, "jd")),
        length=_length(get_table(root, "length")),
        noise=_noise(get_table(root, "noise")),
        docs=_docs(get_table(root, "docs")),
    )


def _weights(table: Mapping) -> dict[str, float]:
    """Bảng trọng số tên → số dương."""
    weights = {key: get_float(table, key) for key in table}
    if not weights or any(value <= 0 for value in weights.values()):
        msg = "bảng trọng số phải có ít nhất một giá trị dương"
        raise ConfigError(msg)
    return weights


def _ranges(table: Mapping) -> dict[str, tuple[float, float]]:
    """Bảng cấp bậc → khoảng ``[thấp, cao]``, đủ mọi cấp bậc."""
    ranges: dict[str, tuple[float, float]] = {}
    for key in SENIORITIES:
        pair = [item for item in get_list(table, key) if isinstance(item, int | float)]
        if len(pair) != 2 or pair[0] > pair[1]:  # noqa: PLR2004 -- khoảng [thấp, cao]
            msg = f"years_by_seniority.{key} phải là [thấp, cao]"
            raise ConfigError(msg)
        ranges[key] = (float(pair[0]), float(pair[1]))
    return ranges


def _scale(table: Mapping) -> ScaleSettings:
    """Đọc mục ``[scale]``."""
    return ScaleSettings(
        s_layer_cvs=get_int(table, "s_layer_cvs"),
        levels=get_int_list(table, "levels"),
        t_layer_cvs=get_int(table, "t_layer_cvs"),
        open_jds=get_int(table, "open_jds"),
        closed_jds=get_int(table, "closed_jds"),
        hard_negatives_per_kind=get_int(table, "hard_negatives_per_kind"),
    )


def _population(table: Mapping, seniority_weights: dict[str, float]) -> PopulationSettings:
    """Đọc mục ``[population]``."""
    return PopulationSettings(
        vi_fraction=get_float(table, "vi_fraction"),
        recent_fraction=get_float(table, "recent_fraction"),
        recent_months=get_int(table, "recent_months"),
        archive_start_year=get_int(table, "archive_start_year"),
        career_switch_rate=get_float(table, "career_switch_rate"),
        optional_skills_min=get_int(table, "optional_skills_min"),
        optional_skills_max=get_int(table, "optional_skills_max"),
        core_skill_keep=get_float(table, "core_skill_keep"),
        wish_to_learn_max=get_int(table, "wish_to_learn_max"),
        seniority_weights=seniority_weights,
        location_weights=_weights(get_table(table, "location_weights")),
        degree_weights=_weights(get_table(table, "degree_weights")),
        years_by_seniority=_ranges(get_table(table, "years_by_seniority")),
    )


def _jd(table: Mapping) -> JdSettings:
    """Đọc mục ``[jd]``."""
    return JdSettings(
        cap_min=get_int(table, "cap_min"),
        cap_max=get_int(table, "cap_max"),
        must_min=get_int(table, "must_min"),
        must_max=get_int(table, "must_max"),
        nice_min=get_int(table, "nice_min"),
        nice_max=get_int(table, "nice_max"),
        remote_ok_rate=get_float(table, "remote_ok_rate"),
        open_posted_within_days=get_int(table, "open_posted_within_days"),
        seniority_weights=_weights(get_table(table, "seniority_weights")),
        min_years={key: get_int(get_table(table, "min_years"), key) for key in SENIORITIES},
    )


def _length(table: Mapping) -> LengthSettings:
    """Đọc mục ``[length]``."""
    return LengthSettings(
        median_tokens=get_int(table, "median_tokens"),
        sigma=get_float(table, "sigma"),
        min_tokens=get_int(table, "min_tokens"),
        max_tokens=get_int(table, "max_tokens"),
        tokens_per_word_vi=get_float(table, "tokens_per_word_vi"),
        tokens_per_word_en=get_float(table, "tokens_per_word_en"),
    )


def _noise(table: Mapping) -> NoiseSettings:
    """Đọc mục ``[noise]``."""
    names = NoiseSettings.__dataclass_fields__
    return NoiseSettings(**{name: get_float(table, name) for name in names})


def _docs(table: Mapping) -> DocSettings:
    """Đọc mục ``[docs]``."""
    return DocSettings(
        templates=get_str_list(table, "templates"),
        font_regular=get_str(table, "font_regular"),
        font_bold=get_str(table, "font_bold"),
    )

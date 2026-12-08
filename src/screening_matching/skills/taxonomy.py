"""Danh mục kỹ năng IT nội bộ và bảng alias (SPEC §4D), đọc từ ``configs/skills/``."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError

MASTER_FILE: Final = "skills_master.csv"
ALIAS_FILE: Final = "skills_alias.csv"


@dataclass(frozen=True, slots=True)
class Skill:
    """Một kỹ năng chuẩn.

    Attributes:
        canonical_id: Mã chuẩn (``spring_boot``).
        name: Tên hiển thị chuẩn (``Spring Boot``).
        category: Nhóm (ngôn ngữ, framework, CSDL...).
    """

    canonical_id: str
    name: str
    category: str


@dataclass(frozen=True, slots=True)
class SkillTaxonomy:
    """Danh mục kỹ năng và alias.

    Attributes:
        skills: Kỹ năng theo mã chuẩn, theo thứ tự trong file master.
        aliases: Alias (đã ``casefold``) → mã chuẩn. Gồm cả tên chuẩn.
        surface_forms: Mã chuẩn → các cách viết gốc (tên chuẩn đứng đầu).
    """

    skills: dict[str, Skill]
    aliases: dict[str, str]
    surface_forms: dict[str, tuple[str, ...]]

    def ids(self) -> tuple[str, ...]:
        """Danh sách mã chuẩn theo thứ tự cố định.

        Returns:
            Các mã chuẩn.
        """
        return tuple(self.skills)

    def name(self, canonical_id: str) -> str:
        """Tên hiển thị của một kỹ năng.

        Args:
            canonical_id: Mã chuẩn.

        Returns:
            Tên chuẩn.

        Raises:
            KeyError: Nếu mã không có trong danh mục.
        """
        return self.skills[canonical_id].name


def read_alias_csv(path: Path) -> list[tuple[str, str]]:
    """Đọc file CSV hai cột ``alias,canonical_id``.

    Args:
        path: File CSV.

    Returns:
        Các cặp (alias, mã chuẩn) theo thứ tự trong file.

    Raises:
        ConfigError: Nếu file thiếu hoặc sai tiêu đề.
    """
    rows = _read_csv(path, ("alias", "canonical_id"))
    return [(row["alias"], row["canonical_id"]) for row in rows]


def load_taxonomy(skills_dir: Path) -> SkillTaxonomy:
    """Đọc ``skills_master.csv`` và ``skills_alias.csv``.

    Args:
        skills_dir: Thư mục ``configs/skills``.

    Returns:
        Danh mục kỹ năng.

    Raises:
        ConfigError: Nếu mã trùng, alias trùng hoặc alias trỏ tới mã không tồn tại.
    """
    skills: dict[str, Skill] = {}
    for row in _read_csv(skills_dir / MASTER_FILE, ("canonical_id", "name", "category")):
        skill = Skill(row["canonical_id"], row["name"], row["category"])
        if skill.canonical_id in skills:
            msg = f"mã kỹ năng trùng: {skill.canonical_id}"
            raise ConfigError(msg)
        skills[skill.canonical_id] = skill
    aliases: dict[str, str] = {}
    forms: dict[str, list[str]] = {skill_id: [] for skill_id in skills}
    for alias, skill_id in read_alias_csv(skills_dir / ALIAS_FILE):
        key = alias.casefold()
        if skill_id not in skills:
            msg = f"alias '{alias}' trỏ tới mã không tồn tại: {skill_id}"
            raise ConfigError(msg)
        if key in aliases:
            msg = f"alias trùng: {alias}"
            raise ConfigError(msg)
        aliases[key] = skill_id
        forms[skill_id].append(alias)
    for skill in skills.values():
        if skill.name.casefold() not in aliases:
            msg = f"tên chuẩn '{skill.name}' phải có trong {ALIAS_FILE}"
            raise ConfigError(msg)
    surface = {
        skill_id: _name_first(skills[skill_id].name, items) for skill_id, items in forms.items()
    }
    return SkillTaxonomy(skills=skills, aliases=aliases, surface_forms=surface)


def _name_first(name: str, forms: list[str]) -> tuple[str, ...]:
    """Đưa tên chuẩn lên đầu danh sách cách viết."""
    return (name, *(form for form in forms if form != name))


def _read_csv(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    """Đọc CSV UTF-8 có tiêu đề và kiểm tra đủ cột."""
    if not path.is_file():
        msg = f"không tìm thấy {path}"
        raise ConfigError(msg)
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in required if column not in (reader.fieldnames or [])]
        if missing:
            msg = f"{path}: thiếu cột {missing}"
            raise ConfigError(msg)
        return list(reader)

"""Nhóm vai trò và kho từ/mẫu câu của bộ sinh (``configs/generator/``)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import ConfigError, read_toml
from screening_matching.skills.taxonomy import SkillTaxonomy, read_alias_csv
from screening_matching.typed_mapping import (
    Mapping,
    as_mapping,
    get_float,
    get_list,
    get_str,
    get_str_list,
    get_table,
)

LANGS: Final = ("vi", "en")


@dataclass(frozen=True, slots=True)
class RoleFamily:
    """Một nhóm vai trò (Java backend, QA...).

    Attributes:
        family_id: Mã nhóm.
        weight: Tỷ trọng trong kho CV.
        titles: Chức danh theo ngôn ngữ.
        core: Kỹ năng gần như bắt buộc.
        optional: Kỹ năng rút ngẫu nhiên.
        any_of: Các nhóm kỹ năng thay thế; hồ sơ phải có đủ ít nhất một nhóm.
    """

    family_id: str
    weight: float
    titles: dict[str, str]
    core: tuple[str, ...]
    optional: tuple[str, ...]
    any_of: tuple[tuple[str, ...], ...]


@dataclass(frozen=True, slots=True)
class TextBank:
    """Kho từ và mẫu câu.

    Attributes:
        lists: Danh sách từ theo khóa phẳng (``names.surnames``, ``domains.vi``...).
        labels: Nhãn theo khóa phẳng (``sections.vi.skills``, ``seniority_prefix.senior_en``...).
        code_mix: Cặp (cụm tiếng Việt, cụm tiếng Anh) để trộn ngôn ngữ.
    """

    lists: dict[str, tuple[str, ...]]
    labels: dict[str, str]
    code_mix: tuple[tuple[str, str], ...]

    def items(self, key: str) -> tuple[str, ...]:
        """Danh sách từ theo khóa.

        Args:
            key: Khóa phẳng.

        Returns:
            Các phần tử.

        Raises:
            KeyError: Nếu khóa không tồn tại.
        """
        return self.lists[key]

    def label(self, key: str) -> str:
        """Nhãn theo khóa.

        Args:
            key: Khóa phẳng.

        Returns:
            Chuỗi nhãn.

        Raises:
            KeyError: Nếu khóa không tồn tại.
        """
        return self.labels[key]


@dataclass(frozen=True, slots=True)
class Catalog:
    """Mọi dữ liệu tĩnh mà bộ sinh cần.

    Attributes:
        taxonomy: Danh mục kỹ năng.
        roles: Nhóm vai trò theo mã, thứ tự cố định.
        bank: Kho từ.
        heldout: Mã chuẩn → các cách viết KHÔNG có trong bảng alias (thử bước embedding §4D).
    """

    taxonomy: SkillTaxonomy
    roles: dict[str, RoleFamily]
    bank: TextBank
    heldout: dict[str, tuple[str, ...]]


def load_roles(path: Path, taxonomy: SkillTaxonomy) -> dict[str, RoleFamily]:
    """Đọc ``roles.toml`` và kiểm tra mọi kỹ năng có trong danh mục.

    Args:
        path: File ``roles.toml``.
        taxonomy: Danh mục kỹ năng.

    Returns:
        Nhóm vai trò theo mã.

    Raises:
        ConfigError: Nếu một kỹ năng không có trong ``skills_master.csv``.
    """
    roles: dict[str, RoleFamily] = {}
    for family_id, value in get_table(read_toml(path), "roles").items():
        table = as_mapping(value, f"roles.{family_id}")
        groups = get_list(table, "any_of") if "any_of" in table else []
        any_of = tuple(tuple(_str_items(group, family_id)) for group in groups)
        role = RoleFamily(
            family_id=family_id,
            weight=get_float(table, "weight"),
            titles={lang: get_str(table, f"title_{lang}") for lang in LANGS},
            core=get_str_list(table, "core"),
            optional=get_str_list(table, "optional"),
            any_of=any_of,
        )
        mentioned = {*role.core, *role.optional, *(skill for group in any_of for skill in group)}
        unknown = mentioned - set(taxonomy.skills)
        if unknown:
            msg = f"roles.{family_id}: kỹ năng không có trong danh mục: {sorted(unknown)}"
            raise ConfigError(msg)
        roles[family_id] = role
    return roles


def load_bank(path: Path) -> TextBank:
    """Đọc ``text_bank.toml`` thành các khóa phẳng.

    Args:
        path: File ``text_bank.toml``.

    Returns:
        Kho từ.
    """
    root = read_toml(path)
    lists: dict[str, tuple[str, ...]] = {}
    labels: dict[str, str] = {}
    _flatten(root, "", lists, labels)
    pairs = get_list(get_table(root, "sentences"), "code_mix")
    code_mix = tuple(_pair(item) for item in pairs)
    return TextBank(lists=lists, labels=labels, code_mix=code_mix)


def load_catalog(configs: Path, taxonomy: SkillTaxonomy) -> Catalog:
    """Đọc toàn bộ dữ liệu tĩnh của bộ sinh.

    Args:
        configs: Thư mục ``configs/``.
        taxonomy: Danh mục kỹ năng.

    Returns:
        Catalog.

    Raises:
        ConfigError: Nếu alias giữ lại trỏ tới mã không tồn tại hoặc trùng bảng alias.
    """
    heldout: dict[str, list[str]] = {}
    for alias, skill_id in read_alias_csv(configs / "generator" / "heldout_aliases.csv"):
        if skill_id not in taxonomy.skills or alias.casefold() in taxonomy.aliases:
            msg = f"heldout alias không hợp lệ: {alias}"
            raise ConfigError(msg)
        heldout.setdefault(skill_id, []).append(alias)
    return Catalog(
        taxonomy=taxonomy,
        roles=load_roles(configs / "generator" / "roles.toml", taxonomy),
        bank=load_bank(configs / "generator" / "text_bank.toml"),
        heldout={key: tuple(value) for key, value in heldout.items()},
    )


def _flatten(
    table: Mapping, prefix: str, lists: dict[str, tuple[str, ...]], labels: dict[str, str]
) -> None:
    """Duyệt bảng TOML lồng nhau, gom danh sách chuỗi và chuỗi đơn theo khóa phẳng."""
    for key, value in table.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict):
            _flatten(value, f"{path}.", lists, labels)
        elif isinstance(value, str):
            labels[path] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            lists[path] = tuple(str(item) for item in value)


def _pair(item: object) -> tuple[str, str]:
    """Một cặp chuỗi trong ``code_mix``."""
    if isinstance(item, list) and len(item) == 2 and all(isinstance(x, str) for x in item):  # noqa: PLR2004 -- cặp (VI, EN)
        return str(item[0]), str(item[1])
    msg = "code_mix phải gồm các cặp [tiếng Việt, tiếng Anh]"
    raise ConfigError(msg)


def _str_items(group: object, family_id: str) -> list[str]:
    """Một nhóm ``any_of`` phải là danh sách chuỗi."""
    if isinstance(group, list) and all(isinstance(item, str) for item in group):
        return [str(item) for item in group]
    msg = f"roles.{family_id}.any_of phải là danh sách các danh sách chuỗi"
    raise ConfigError(msg)

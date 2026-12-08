"""Kiểm tra danh mục kỹ năng, alias và dữ liệu tĩnh của bộ sinh."""

from __future__ import annotations

from pathlib import Path

import pytest

from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import ConfigError
from screening_matching.skills.taxonomy import load_taxonomy
from tests.gen_helpers import real_catalog


def test_taxonomy_maps_aliases_case_insensitively() -> None:
    """Alias tra được không phân biệt hoa thường và tên chuẩn đứng đầu danh sách cách viết."""
    taxonomy = load_taxonomy(find_repo_root().configs / "skills")
    assert taxonomy.aliases["reactjs"] == "react"
    assert taxonomy.aliases["k8s"] == "kubernetes"
    assert taxonomy.surface_forms["csharp"][0] == "C#"


def test_heldout_aliases_are_not_in_alias_table() -> None:
    """Alias giữ lại không có trong bảng alias, để thử bước embedding ở M2."""
    catalog = real_catalog()
    for forms in catalog.heldout.values():
        for form in forms:
            assert form.casefold() not in catalog.taxonomy.aliases


def test_roles_only_use_known_skills() -> None:
    """Mọi kỹ năng trong nhóm vai trò đều có trong danh mục."""
    catalog = real_catalog()
    known = set(catalog.taxonomy.skills)
    for role in catalog.roles.values():
        assert set(role.core) <= known
        assert set(role.optional) <= known


def test_duplicate_alias_is_rejected(tmp_path: Path) -> None:
    """Alias trùng (không phân biệt hoa thường) bị từ chối."""
    (tmp_path / "skills_master.csv").write_text(
        "canonical_id,name,category,esco_uri\nreact,React,framework,\n", encoding="utf-8"
    )
    (tmp_path / "skills_alias.csv").write_text(
        "alias,canonical_id\nReact,react\nREACT,react\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="alias trùng"):
        load_taxonomy(tmp_path)

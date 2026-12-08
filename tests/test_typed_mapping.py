"""Test cho ``screening_matching.typed_mapping``."""

from __future__ import annotations

import pytest

from screening_matching.typed_mapping import (
    MappingError,
    as_mapping,
    get_bool,
    get_float,
    get_int,
    get_int_list,
    get_int_or,
    get_str,
    get_str_list,
    get_table,
)


def test_scalar_getters_return_typed_values() -> None:
    """Mỗi getter trả đúng kiểu khi giá trị hợp lệ."""
    table: dict[str, object] = {"s": "a", "i": 3, "f": 1.5, "b": True, "t": {"x": 1}}
    assert get_str(table, "s") == "a"
    assert get_int(table, "i") == 3
    assert get_float(table, "f") == 1.5
    assert get_bool(table, "b") is True
    assert get_table(table, "t") == {"x": 1}


def test_get_float_accepts_int_but_not_bool() -> None:
    """Số nguyên được chuyển sang float; bool không được coi là số."""
    assert get_float({"v": 2}, "v") == 2.0
    with pytest.raises(MappingError):
        get_float({"v": True}, "v")


def test_get_int_rejects_bool_and_missing_key() -> None:
    """Bool không phải int hợp lệ; thiếu khóa thì báo lỗi."""
    with pytest.raises(MappingError):
        get_int({"v": False}, "v")
    with pytest.raises(MappingError):
        get_int({}, "v")


def test_list_getters_reject_mixed_types() -> None:
    """Danh sách có phần tử sai kiểu bị từ chối."""
    assert get_int_list({"v": [1, 2]}, "v") == (1, 2)
    assert get_str_list({"v": ["a"]}, "v") == ("a",)
    with pytest.raises(MappingError):
        get_int_list({"v": [1, "2"]}, "v")
    with pytest.raises(MappingError):
        get_str_list({"v": ["a", 1]}, "v")


def test_get_int_or_uses_default_only_when_missing() -> None:
    """Giá trị mặc định chỉ dùng khi thiếu khóa."""
    assert get_int_or({}, "v", 7) == 7
    assert get_int_or({"v": 1}, "v", 7) == 1


def test_as_mapping_rejects_non_dict() -> None:
    """Giá trị không phải dict khóa chuỗi bị từ chối."""
    assert as_mapping({"a": 1}, "x") == {"a": 1}
    with pytest.raises(MappingError):
        as_mapping([1], "x")

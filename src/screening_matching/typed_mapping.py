"""Lấy giá trị có kiểu từ dict dạng JSON/TOML, báo lỗi rõ ràng khi sai cấu trúc.

Dùng chung cho file cấu hình TOML và phản hồi JSON từ llama-server.
"""

from __future__ import annotations

type Mapping = dict[str, object]


class MappingError(ValueError):
    """Thiếu khóa hoặc giá trị sai kiểu."""


def get_table(table: Mapping, key: str) -> Mapping:
    """Lấy bảng con bắt buộc.

    Args:
        table: Bảng cha.
        key: Tên khóa.

    Returns:
        Bảng con.

    Raises:
        MappingError: Nếu thiếu khóa hoặc giá trị không phải bảng.
    """
    value = _require(table, key)
    if not isinstance(value, dict):
        msg = f"khóa '{key}' phải là bảng"
        raise MappingError(msg)
    return value


def get_str(table: Mapping, key: str) -> str:
    """Lấy chuỗi bắt buộc.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Giá trị chuỗi.

    Raises:
        MappingError: Nếu thiếu khóa hoặc sai kiểu.
    """
    value = _require(table, key)
    if not isinstance(value, str):
        msg = f"khóa '{key}' phải là chuỗi"
        raise MappingError(msg)
    return value


def get_int(table: Mapping, key: str) -> int:
    """Lấy số nguyên bắt buộc (không chấp nhận bool).

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Giá trị số nguyên.

    Raises:
        MappingError: Nếu thiếu khóa hoặc sai kiểu.
    """
    value = _require(table, key)
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"khóa '{key}' phải là số nguyên"
        raise MappingError(msg)
    return value


def get_float(table: Mapping, key: str) -> float:
    """Lấy số thực bắt buộc; số nguyên được chuyển sang ``float``.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Giá trị số thực.

    Raises:
        MappingError: Nếu thiếu khóa hoặc sai kiểu.
    """
    value = _require(table, key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = f"khóa '{key}' phải là số"
        raise MappingError(msg)
    return float(value)


def get_bool(table: Mapping, key: str) -> bool:
    """Lấy giá trị bool bắt buộc.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Giá trị bool.

    Raises:
        MappingError: Nếu thiếu khóa hoặc sai kiểu.
    """
    value = _require(table, key)
    if not isinstance(value, bool):
        msg = f"khóa '{key}' phải là true/false"
        raise MappingError(msg)
    return value


def get_int_list(table: Mapping, key: str) -> tuple[int, ...]:
    """Lấy danh sách số nguyên bắt buộc.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Tuple các số nguyên.

    Raises:
        MappingError: Nếu thiếu khóa hoặc có phần tử sai kiểu.
    """
    items = _require_list(table, key)
    numbers = tuple(item for item in items if isinstance(item, int) and not isinstance(item, bool))
    if len(numbers) != len(items):
        msg = f"khóa '{key}' phải là danh sách số nguyên"
        raise MappingError(msg)
    return numbers


def get_str_list(table: Mapping, key: str) -> tuple[str, ...]:
    """Lấy danh sách chuỗi bắt buộc.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Tuple các chuỗi.

    Raises:
        MappingError: Nếu thiếu khóa hoặc có phần tử sai kiểu.
    """
    items = _require_list(table, key)
    strings = tuple(item for item in items if isinstance(item, str))
    if len(strings) != len(items):
        msg = f"khóa '{key}' phải là danh sách chuỗi"
        raise MappingError(msg)
    return strings


def _require(table: Mapping, key: str) -> object:
    """Trả giá trị của khóa bắt buộc, báo lỗi nếu thiếu."""
    if key not in table:
        msg = f"thiếu khóa bắt buộc '{key}'"
        raise MappingError(msg)
    return table[key]


def _require_list(table: Mapping, key: str) -> list[object]:
    """Trả danh sách của khóa bắt buộc, báo lỗi nếu không phải danh sách."""
    value = _require(table, key)
    if not isinstance(value, list):
        msg = f"khóa '{key}' phải là danh sách"
        raise MappingError(msg)
    return value


def get_int_or(table: Mapping, key: str, default: int) -> int:
    """Lấy số nguyên tùy chọn.

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.
        default: Giá trị trả về khi thiếu khóa.

    Returns:
        Giá trị số nguyên hoặc ``default``.

    Raises:
        MappingError: Nếu khóa có mặt nhưng sai kiểu.
    """
    return get_int(table, key) if key in table else default


def get_list(table: Mapping, key: str) -> list[object]:
    """Lấy danh sách bắt buộc (phần tử chưa kiểm tra kiểu).

    Args:
        table: Bảng chứa khóa.
        key: Tên khóa.

    Returns:
        Danh sách.

    Raises:
        MappingError: Nếu thiếu khóa hoặc không phải danh sách.
    """
    return _require_list(table, key)


def as_mapping(value: object, where: str) -> Mapping:
    """Ép một giá trị JSON về dict, báo lỗi nếu không phải.

    Args:
        value: Giá trị cần kiểm tra.
        where: Mô tả vị trí để đưa vào thông báo lỗi.

    Returns:
        Giá trị dưới dạng dict.

    Raises:
        MappingError: Nếu giá trị không phải dict.
    """
    if not isinstance(value, dict):
        msg = f"{where} phải là object"
        raise MappingError(msg)
    return value

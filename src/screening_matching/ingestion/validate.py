"""Kiểm tra output của SLM sau khi sinh (SPEC §4C "Phát hiện lỗi").

Ba lớp kiểm tra: parse được JSON, khớp ``ir_schema.json`` (jsonschema, vì converter của llama.cpp
có thể bỏ qua keyword mà không báo), và từng giá trị trích ra có căn cứ trong text nguồn.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Final

from jsonschema import Draft202012Validator

from screening_matching.text.vietnamese import strip_diacritics
from screening_matching.typed_mapping import Mapping

_NON_ALNUM: Final = re.compile(r"[\W_]+")
# Chuỗi quá ngắn (ví dụ "C", "R", "Go") khớp ngẫu nhiên ở mọi nơi nên kiểm căn cứ không có nghĩa.
MIN_GROUNDED_LENGTH: Final = 3
_GROUNDED_FIELDS: Final = ("headline", "location")
_GROUNDED_LISTS: Final = ("skills", "learning", "languages")


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """Kết quả kiểm tra một output.

    Attributes:
        ir: Object đã parse, hoặc ``None`` nếu không parse được.
        errors: Lỗi schema (đường dẫn: thông điệp), rỗng nếu hợp lệ.
        ungrounded: Giá trị không tìm thấy trong text nguồn (dạng ``trường=giá trị``).
    """

    ir: Mapping | None
    errors: tuple[str, ...]
    ungrounded: tuple[str, ...]

    @property
    def valid(self) -> bool:
        """Parse được và khớp schema."""
        return self.ir is not None and not self.errors


def validate_output(content: str, schema: Mapping, source_text: str) -> ValidationResult:
    """Parse, kiểm schema và kiểm căn cứ cho một output.

    Args:
        content: Nội dung model trả về.
        schema: ``ir_schema.json`` đã đọc.
        source_text: Text CV đã đưa vào model.

    Returns:
        Kết quả kiểm tra.
    """
    try:
        data = json.loads(content)
    except json.JSONDecodeError as error:
        return ValidationResult(None, (f"$: không phải JSON ({error.msg})",), ())
    if not isinstance(data, dict):
        return ValidationResult(None, ("$: không phải object",), ())
    ir: Mapping = data
    errors = schema_errors(ir, schema)
    return ValidationResult(ir, errors, ungrounded_values(ir, source_text))


def schema_errors(data: Mapping, schema: Mapping) -> tuple[str, ...]:
    """Lỗi schema theo thứ tự đường dẫn.

    Args:
        data: Object cần kiểm.
        schema: JSON Schema.

    Returns:
        Các lỗi dạng ``đường/dẫn: thông điệp``.
    """
    validator = Draft202012Validator(schema)
    found = sorted(validator.iter_errors(data), key=lambda error: list(map(str, error.path)))
    return tuple(f"{'/'.join(map(str, error.path)) or '$'}: {error.message}" for error in found)


def ungrounded_values(ir: Mapping, source_text: str) -> tuple[str, ...]:
    """Giá trị chuỗi trích ra mà không xuất hiện trong text nguồn.

    So sánh sau khi bỏ dấu, chữ thường và bỏ mọi ký tự không phải chữ/số, để chịu được xuống
    dòng, gạch nối do PDF ngắt từ và text mất dấu.

    Args:
        ir: IR đã parse.
        source_text: Text CV.

    Returns:
        Các giá trị không có căn cứ, dạng ``trường=giá trị``.
    """
    haystack = _squash(source_text)
    found: list[str] = []
    for field, value in _string_values(ir):
        needle = _squash(value)
        if len(needle) >= MIN_GROUNDED_LENGTH and needle not in haystack:
            found.append(f"{field}={value}")
    return tuple(found)


def _string_values(ir: Mapping) -> list[tuple[str, str]]:
    """Các cặp (trường, giá trị chuỗi) cần kiểm căn cứ; bỏ qua ngày và trường suy ra."""
    pairs = [(name, ir[name]) for name in _GROUNDED_FIELDS if isinstance(ir.get(name), str)]
    for name in _GROUNDED_LISTS:
        pairs.extend((name, item) for item in _list(ir.get(name)) if isinstance(item, str))
    for job in _list(ir.get("experiences")):
        if isinstance(job, dict):
            pairs.extend(
                (f"experiences.{key}", job[key])
                for key in ("title", "company")
                if isinstance(job.get(key), str)
            )
            pairs.extend(
                ("experiences.skills", item)
                for item in _list(job.get("skills"))
                if isinstance(item, str)
            )
    return [(name, value) for name, value in pairs if isinstance(value, str)]


def _list(value: object) -> list[object]:
    """Giá trị nếu là list, ngược lại list rỗng."""
    return list(value) if isinstance(value, list) else []


def _squash(text: str) -> str:
    """Bỏ dấu, chữ thường, bỏ ký tự không phải chữ/số."""
    return _NON_ALNUM.sub("", strip_diacritics(text).casefold())

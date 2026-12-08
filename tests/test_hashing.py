"""Test cho ``screening_matching.repro.hashing``."""

from __future__ import annotations

from pathlib import Path

from screening_matching.repro.hashing import (
    canonical_json,
    combine_keys,
    sha256_bytes,
    sha256_file,
    sha256_json,
)

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_sha256_matches_known_vector() -> None:
    """Hash của chuỗi rỗng khớp giá trị chuẩn."""
    assert sha256_bytes(b"") == EMPTY_SHA256


def test_file_hash_equals_bytes_hash(tmp_path: Path) -> None:
    """Băm file theo khối cho cùng kết quả với băm toàn bộ nội dung."""
    data = bytes(range(256)) * 1000
    path = tmp_path / "blob.bin"
    path.write_bytes(data)
    assert sha256_file(path) == sha256_bytes(data)


def test_json_hash_ignores_key_order() -> None:
    """Thứ tự khóa không làm đổi hash; Unicode được giữ nguyên."""
    assert sha256_json({"a": 1, "b": 2}) == sha256_json({"b": 2, "a": 1})
    assert canonical_json({"k": "Hà Nội"}) == '{"k":"Hà Nội"}'


def test_combine_keys_is_boundary_sensitive() -> None:
    """Ghép khóa phân biệt được vị trí ranh giới giữa các phần."""
    assert combine_keys("ab", "c") != combine_keys("a", "bc")
    assert combine_keys("a", "b") == combine_keys("a", "b")

"""Kiểm tra xử lý chữ tiếng Việt và mã TCVN3."""

from __future__ import annotations

from screening_matching.text.legacy_encoding import decode_tcvn3, encode_tcvn3, looks_like_tcvn3
from screening_matching.text.vietnamese import ascii_slug, strip_diacritics, to_nfc, to_nfd

SAMPLE = "phát triển hệ thống thanh toán ở hà nội, đà nẵng và thành phố hồ chí minh"


def test_strip_diacritics_keeps_base_letters() -> None:
    """Bỏ dấu giữ nguyên chữ cái gốc, kể cả "đ"."""
    assert strip_diacritics("Hà Nội, Đà Nẵng") == "Ha Noi, Da Nang"


def test_nfd_round_trip() -> None:
    """NFD tách dấu rồi NFC ghép lại đúng chuỗi ban đầu."""
    decomposed = to_nfd(SAMPLE)
    assert decomposed != SAMPLE
    assert to_nfc(decomposed) == SAMPLE


def test_ascii_slug() -> None:
    """Slug chỉ còn chữ ASCII thường."""
    assert ascii_slug("Nguyễn Đức") == "nguyenduc"


def test_tcvn3_round_trip_lowercase() -> None:
    """Text chữ thường mã hóa TCVN3 rồi giải mã ra đúng text gốc."""
    encoded = encode_tcvn3(SAMPLE)
    assert encoded != SAMPLE
    assert decode_tcvn3(encoded) == SAMPLE


def test_tcvn3_detection() -> None:
    """Nhận ra text TCVN3 bị đọc nhầm, không báo nhầm text Unicode hay tiếng Anh."""
    assert looks_like_tcvn3(encode_tcvn3(SAMPLE))
    assert not looks_like_tcvn3(SAMPLE)
    assert not looks_like_tcvn3("Developed the payment system using Java and Spring Boot.")

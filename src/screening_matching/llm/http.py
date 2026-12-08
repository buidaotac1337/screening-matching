"""HTTP JSON tối giản (thư viện chuẩn) để gọi llama-server cục bộ."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Final

from screening_matching.typed_mapping import Mapping, as_mapping

ALLOWED_SCHEMES: Final = ("http://", "https://")


class HttpError(RuntimeError):
    """Lỗi khi gọi HTTP (kết nối, mã trạng thái hoặc nội dung không phải JSON)."""


def get_status(url: str, *, timeout_s: float) -> int:
    """Gửi GET và trả mã trạng thái, kể cả mã lỗi 4xx/5xx.

    Args:
        url: Địa chỉ cần gọi.
        timeout_s: Thời gian chờ tối đa (giây).

    Returns:
        Mã trạng thái HTTP.

    Raises:
        HttpError: Nếu không kết nối được.
    """
    request = _request(url, None)
    try:
        # Scheme đã kiểm tra trong _checked; chỉ gọi server cục bộ do code khởi động.
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310
            return int(response.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except (urllib.error.URLError, OSError) as error:
        msg = f"không kết nối được {url}: {error}"
        raise HttpError(msg) from error


def post_json(url: str, payload: Mapping, *, timeout_s: float) -> Mapping:
    """Gửi POST với thân JSON và đọc phản hồi JSON.

    Args:
        url: Địa chỉ cần gọi.
        payload: Thân yêu cầu.
        timeout_s: Thời gian chờ tối đa (giây).

    Returns:
        Phản hồi dạng dict.

    Raises:
        HttpError: Nếu lỗi kết nối, mã trạng thái khác 2xx hoặc phản hồi không phải object JSON.
    """
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = _request(url, body)
    try:
        # Scheme đã kiểm tra trong _checked; chỉ gọi server cục bộ do code khởi động.
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        msg = f"{url} trả {error.code}: {detail}"
        raise HttpError(msg) from error
    except (urllib.error.URLError, OSError) as error:
        msg = f"không kết nối được {url}: {error}"
        raise HttpError(msg) from error
    try:
        return as_mapping(json.loads(raw), "phản hồi")
    except ValueError as error:
        msg = f"phản hồi từ {url} không phải object JSON"
        raise HttpError(msg) from error


def _checked(url: str) -> str:
    """Chỉ cho phép http/https, chặn các scheme như ``file://``."""
    if not url.startswith(ALLOWED_SCHEMES):
        msg = f"chỉ hỗ trợ http/https: {url}"
        raise HttpError(msg)
    return url


def _request(url: str, body: bytes | None) -> urllib.request.Request:
    """Dựng request GET (không thân) hoặc POST JSON, sau khi kiểm tra scheme."""
    checked = _checked(url)
    if body is None:
        return urllib.request.Request(checked, method="GET")  # noqa: S310 - scheme đã kiểm tra
    return urllib.request.Request(  # noqa: S310 - scheme đã kiểm tra
        checked, data=body, method="POST", headers={"Content-Type": "application/json"}
    )

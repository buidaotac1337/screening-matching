"""Gọi endpoint chat của llama-server và đọc thời gian đo (``timings``)."""

from __future__ import annotations

import time
from dataclasses import dataclass

from screening_matching.config.runtime import SamplingParams
from screening_matching.llm.http import post_json
from screening_matching.typed_mapping import (
    Mapping,
    as_mapping,
    get_float,
    get_int,
    get_int_or,
    get_list,
    get_str,
    get_table,
)


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """Một yêu cầu trích xuất.

    Attributes:
        system: Phần prefix cố định (hướng dẫn + schema + ví dụ), giống hệt giữa các request.
        user: Phần thay đổi (văn bản CV).
        sampling: Tham số sampling.
        json_schema: Schema ép định dạng đầu ra; ``None`` để tắt grammar.
        cache_prompt: Cho phép tái dùng prefix cache.
    """

    system: str
    user: str
    sampling: SamplingParams
    json_schema: Mapping | None
    cache_prompt: bool


@dataclass(frozen=True, slots=True)
class Timings:
    """Thời gian đo do llama-server báo cho một request.

    Attributes:
        prompt_n: Số token prompt phải xử lý mới (không tính phần lấy từ cache).
        prompt_ms: Thời gian prefill (ms).
        predicted_n: Số token output.
        predicted_ms: Thời gian decode (ms).
        cache_n: Số token prompt lấy lại từ prefix cache.
    """

    prompt_n: int
    prompt_ms: float
    predicted_n: int
    predicted_ms: float
    cache_n: int

    @property
    def decode_ms_per_token(self) -> float:
        """Thời gian decode trung bình mỗi token (ms); ``0`` nếu không có token."""
        return self.predicted_ms / self.predicted_n if self.predicted_n else 0.0

    @property
    def cache_hit_rate(self) -> float:
        """Tỷ lệ token prompt lấy từ cache = ``cache_n / (cache_n + prompt_n)``."""
        total = self.cache_n + self.prompt_n
        return self.cache_n / total if total else 0.0


@dataclass(frozen=True, slots=True)
class ChatResult:
    """Kết quả một request.

    Attributes:
        content: Nội dung trả về.
        finish_reason: ``stop`` hoặc ``length`` (bị cắt do ``max_tokens``).
        timings: Thời gian đo phía server.
        wall_ms: Thời gian end-to-end đo phía client (ms).
    """

    content: str
    finish_reason: str
    timings: Timings
    wall_ms: float

    @property
    def truncated(self) -> bool:
        """Output bị cắt vì chạm ``max_tokens``."""
        return self.finish_reason == "length"


def build_payload(request: ChatRequest) -> Mapping:
    """Dựng thân JSON cho ``/v1/chat/completions``.

    Args:
        request: Yêu cầu.

    Returns:
        Thân yêu cầu.
    """
    sampling = request.sampling
    payload: Mapping = {
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user},
        ],
        "temperature": sampling.temperature,
        "top_p": sampling.top_p,
        "top_k": sampling.top_k,
        "seed": sampling.seed,
        "max_tokens": sampling.max_tokens,
        "cache_prompt": request.cache_prompt,
    }
    if request.json_schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "cv_ir", "schema": request.json_schema, "strict": True},
        }
    return payload


def parse_chat_response(data: Mapping, wall_ms: float) -> ChatResult:
    """Đọc phản hồi của ``/v1/chat/completions``.

    Args:
        data: Phản hồi JSON.
        wall_ms: Thời gian end-to-end đo phía client.

    Returns:
        Kết quả đã đọc.
    """
    choice = as_mapping(get_list(data, "choices")[0], "choices[0]")
    message = get_table(choice, "message")
    timings = get_table(data, "timings")
    return ChatResult(
        content=get_str(message, "content"),
        finish_reason=get_str(choice, "finish_reason"),
        timings=Timings(
            prompt_n=get_int(timings, "prompt_n"),
            prompt_ms=get_float(timings, "prompt_ms"),
            predicted_n=get_int(timings, "predicted_n"),
            predicted_ms=get_float(timings, "predicted_ms"),
            cache_n=get_int_or(timings, "cache_n", 0),
        ),
        wall_ms=wall_ms,
    )


def chat(base_url: str, request: ChatRequest, *, timeout_s: float = 600.0) -> ChatResult:
    """Gửi một request chat và đo thời gian end-to-end.

    Args:
        base_url: Địa chỉ gốc của server.
        request: Yêu cầu.
        timeout_s: Thời gian chờ tối đa (giây).

    Returns:
        Kết quả.
    """
    started = time.perf_counter()
    data = post_json(f"{base_url}/v1/chat/completions", build_payload(request), timeout_s=timeout_s)
    return parse_chat_response(data, (time.perf_counter() - started) * 1000.0)

"""Gọi SLM trích xuất IR từ text CV, song song theo số slot của server (SPEC §4C)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Protocol

from screening_matching.config.runtime import SamplingParams
from screening_matching.llm.client import ChatRequest, ChatResult, chat
from screening_matching.typed_mapping import Mapping


@dataclass(frozen=True, slots=True)
class ExtractSettings:
    """Cách gọi model cho một lần chạy.

    Attributes:
        system: System prompt đã render (giống hệt từng byte giữa các request).
        schema: Schema ép định dạng, hoặc ``None`` để tắt grammar (arm A0).
        sampling: Tham số sampling.
        cache_prompt: Cho phép tái dùng prefix cache.
        workers: Số request gửi đồng thời (bằng số slot của server).
    """

    system: str
    schema: Mapping | None
    sampling: SamplingParams
    cache_prompt: bool
    workers: int


class Extractor(Protocol):
    """Biến text CV thành output thô của model; trả theo thứ tự hoàn thành."""

    def extract(self, items: list[tuple[str, str]]) -> Iterator[tuple[str, ChatResult]]:
        """Trích xuất nhiều CV.

        Args:
            items: Các cặp (doc_id, text).

        Yields:
            (doc_id, kết quả) theo thứ tự hoàn thành.
        """
        ...


@dataclass(frozen=True, slots=True)
class LlamaExtractor:
    """Trích xuất qua ``llama-server``.

    Attributes:
        base_url: Địa chỉ server.
        settings: Cách gọi model.
        send: Hàm gửi request (thay được trong test).
    """

    base_url: str
    settings: ExtractSettings
    send: Callable[[str, ChatRequest], ChatResult] = chat

    def request(self, text: str) -> ChatRequest:
        """Dựng request cho một CV.

        Args:
            text: Text CV.

        Returns:
            Request chat.
        """
        return ChatRequest(
            system=self.settings.system,
            user=text,
            sampling=self.settings.sampling,
            json_schema=self.settings.schema,
            cache_prompt=self.settings.cache_prompt,
        )

    def extract(self, items: list[tuple[str, str]]) -> Iterator[tuple[str, ChatResult]]:
        """Gửi đồng thời ``workers`` request, trả kết quả theo thứ tự hoàn thành.

        Args:
            items: Các cặp (doc_id, text).

        Yields:
            (doc_id, kết quả).
        """
        with ThreadPoolExecutor(max_workers=self.settings.workers) as pool:
            futures = {
                pool.submit(self.send, self.base_url, self.request(text)): doc_id
                for doc_id, text in items
            }
            for future in as_completed(futures):
                yield futures[future], future.result()

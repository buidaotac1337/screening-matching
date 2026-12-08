"""Server embedding (llama-server ``--embedding`` trên CPU) và client ``/v1/embeddings``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from screening_matching.llm.binaries import LlamaBinaries
from screening_matching.llm.http import post_json
from screening_matching.llm.server import HOST
from screening_matching.typed_mapping import as_mapping, get_list

BATCH_SIZE: Final = 64


@dataclass(frozen=True, slots=True)
class EmbeddingLaunch:
    """Tham số khởi động server embedding.

    Attributes:
        model_path: File GGUF của model embedding.
        ctx_size: Context mỗi request (chuỗi kỹ năng rất ngắn).
        threads: Số luồng CPU.
        log_path: File log.
        ready_timeout_s: Thời gian chờ nạp model tối đa.
    """

    model_path: Path
    ctx_size: int
    threads: int
    log_path: Path
    ready_timeout_s: float = 120.0

    def argv(self, binaries: LlamaBinaries, port: int) -> list[str]:
        """Dòng lệnh khởi động server embedding.

        Args:
            binaries: Binary llama.cpp.
            port: Cổng.

        Returns:
            Tham số dòng lệnh.
        """
        return build_embedding_argv(binaries, self, port)


def build_embedding_argv(binaries: LlamaBinaries, launch: EmbeddingLaunch, port: int) -> list[str]:
    """Dòng lệnh llama-server chế độ embedding, không dùng GPU (điểm nghẽn B4).

    Args:
        binaries: Binary llama.cpp.
        launch: Tham số.
        port: Cổng.

    Returns:
        Tham số dòng lệnh.
    """
    size = str(launch.ctx_size)
    return [
        str(binaries.server),
        *("--model", str(launch.model_path)),
        *("--host", HOST, "--port", str(port)),
        *("--device", "none", "--n-gpu-layers", "0"),
        "--embedding",
        *("--ctx-size", size, "--batch-size", size, "--ubatch-size", size),
        *("--threads", str(launch.threads)),
        "--no-webui",
    ]


@dataclass(frozen=True, slots=True)
class EmbeddingClient:
    """Gọi ``/v1/embeddings`` theo lô.

    Attributes:
        base_url: Địa chỉ gốc của server.
        timeout_s: Thời gian chờ mỗi lô.
    """

    base_url: str
    timeout_s: float = 120.0

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embedding của từng chuỗi, cùng thứ tự đầu vào.

        Args:
            texts: Các chuỗi.

        Returns:
            Các vector.
        """
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            data = post_json(
                f"{self.base_url}/v1/embeddings", {"input": batch}, timeout_s=self.timeout_s
            )
            items = [as_mapping(item, "data[]") for item in get_list(data, "data")]
            items.sort(key=lambda item: int(str(item.get("index", 0))))
            vectors.extend(_floats(get_list(item, "embedding")) for item in items)
        return vectors


def _floats(values: list[object]) -> list[float]:
    """Ép danh sách số JSON về ``float``."""
    return [float(value) for value in values if isinstance(value, int | float)]

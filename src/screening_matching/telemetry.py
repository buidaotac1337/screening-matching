"""Telemetry JSONL: mỗi request LLM một dòng, tên trường theo OpenTelemetry GenAI (SPEC §4J).

Thuộc tính ``gen_ai.*`` còn ở trạng thái Development; phiên bản semconv được ghim ở đây và ghi
vào từng dòng. **Không ghi** text CV, prompt hay output thô; chỉ mã giả danh và số đo.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Protocol

from screening_matching.config.runtime import SamplingParams
from screening_matching.llm.client import ChatResult

SEMCONV_VERSION: Final = "1.37.0"  # [KIỂM TRA] đối chiếu khi nâng cấp semconv GenAI
PROVIDER: Final = "llama.cpp"
TELEMETRY_FILE: Final = "benchmarks/telemetry.jsonl"


class TelemetrySink(Protocol):
    """Nơi nhận bản ghi telemetry."""

    def write(self, record: dict[str, object]) -> None:
        """Ghi một bản ghi.

        Args:
            record: Bản ghi.
        """
        ...


@dataclass(slots=True)
class JsonlTelemetry:
    """Ghi nối vào một file JSONL, an toàn giữa các luồng (một logger duy nhất).

    Attributes:
        path: File đích.
    """

    path: Path
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def write(self, record: dict[str, object]) -> None:
        """Ghi một dòng.

        Args:
            record: Bản ghi.
        """
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Ngữ cảnh của một request LLM.

    Attributes:
        run_id: Lần chạy.
        manifest_hash: Hash manifest.
        mode: ``audit`` hoặc ``throughput``.
        model: Mã model trong ``models.toml``.
        sampling: Tham số sampling.
        concurrency: Số slot song song.
    """

    run_id: str
    manifest_hash: str
    mode: str
    model: str
    sampling: SamplingParams
    concurrency: int


@dataclass(frozen=True, slots=True)
class Outcome:
    """Kết quả kiểm output của một tài liệu.

    Attributes:
        doc_id: Mã giả danh.
        stage: Bước (``extract``).
        extract_key: Khóa cache.
        valid: Khớp schema.
        ungrounded: Số giá trị không có căn cứ.
        output_sha256: sha256 output thô.
    """

    doc_id: str
    stage: str
    extract_key: str
    valid: bool
    ungrounded: int
    output_sha256: str


def llm_record(ctx: RequestContext, outcome: Outcome, result: ChatResult) -> dict[str, object]:
    """Một dòng telemetry.

    TTFT xấp xỉ bằng e2e trừ thời gian decode do server báo (request không stream), gồm cả thời
    gian chờ slot và prefill.

    Args:
        ctx: Ngữ cảnh request.
        outcome: Kết quả kiểm.
        result: Kết quả gọi model.

    Returns:
        Bản ghi.
    """
    timings = result.timings
    ttft = max(result.wall_ms - timings.predicted_ms, 0.0)
    tpot = (result.wall_ms - ttft) / (timings.predicted_n - 1) if timings.predicted_n > 1 else 0.0
    trace = hashlib.sha256(f"{ctx.run_id}:{outcome.doc_id}".encode()).hexdigest()[:32]
    return {
        "ts": datetime.now(tz=UTC).isoformat(),
        "trace_id": trace,
        "run_id": ctx.run_id,
        "manifest_hash": ctx.manifest_hash,
        "semconv": SEMCONV_VERSION,
        "mode": ctx.mode,
        "doc_id": outcome.doc_id,
        "stage": outcome.stage,
        "extract_key": outcome.extract_key,
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": PROVIDER,
        "gen_ai.request.model": ctx.model,
        "gen_ai.request.temperature": ctx.sampling.temperature,
        "gen_ai.request.seed": ctx.sampling.seed,
        "gen_ai.usage.input_tokens": timings.prompt_n + timings.cache_n,
        "input_tokens_cached": timings.cache_n,
        "gen_ai.usage.output_tokens": timings.predicted_n,
        "gen_ai.response.finish_reasons": [result.finish_reason],
        "ttft_ms": round(ttft, 2),
        "prefill_ms": round(timings.prompt_ms, 2),
        "decode_ms": round(timings.predicted_ms, 2),
        "e2e_ms": round(result.wall_ms, 2),
        "tpot_ms": round(tpot, 3),
        "concurrency": ctx.concurrency,
        "schema_valid": outcome.valid,
        "truncated": result.truncated,
        "unsupported_values": outcome.ungrounded,
        "output_sha256": outcome.output_sha256,
    }

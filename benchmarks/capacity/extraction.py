"""Đo số token output với schema nháp và chi phí grammar theo mức song song (§10.4 mục 2, 4)."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from benchmarks.capacity.fixtures import CvFixture, load_fixtures
from benchmarks.capacity.plan import ExtractionPlan
from screening_matching.ingestion.prompt import load_schema, render_system_prompt, required_keys
from screening_matching.llm.client import ChatRequest, ChatResult, chat
from screening_matching.llm.server import LlamaServer, ServerLaunch
from screening_matching.repro.model_check import require_verified
from screening_matching.repro.run_context import RunContext
from screening_matching.typed_mapping import Mapping

LOGGER = logging.getLogger(__name__)
# Mỗi mức song song chạy đủ số request để mọi slot đều bận ít nhất hai lượt.
ROUNDS_PER_SLOT: Final = 2


@dataclass(frozen=True, slots=True)
class ExtractionSample:
    """Số đo của một request trích xuất.

    Attributes:
        model_id: Model.
        fixture: Tên CV mẫu.
        language: Ngôn ngữ CV.
        length_class: Nhóm độ dài CV.
        parallel: Số slot của server.
        grammar: Có ép JSON schema hay không.
        prompt_tokens: Token prompt phải prefill (không tính phần từ cache).
        cached_tokens: Token prompt lấy từ prefix cache.
        output_tokens: Token output.
        prefill_ms: Thời gian prefill.
        decode_ms: Thời gian decode.
        wall_ms: Thời gian end-to-end phía client.
        truncated: Output bị cắt vì ``max_tokens``.
        valid_json: Output parse được và có đủ khóa bắt buộc cấp gốc.
    """

    model_id: str
    fixture: str
    language: str
    length_class: str
    parallel: int
    grammar: bool
    prompt_tokens: int
    cached_tokens: int
    output_tokens: int
    prefill_ms: float
    decode_ms: float
    wall_ms: float
    truncated: bool
    valid_json: bool


def is_valid_output(content: str, required: frozenset[str]) -> bool:
    """Kiểm tra output là object JSON có đủ khóa bắt buộc cấp gốc.

    Args:
        content: Nội dung model trả về.
        required: Các khóa bắt buộc.

    Returns:
        ``True`` nếu hợp lệ.
    """
    try:
        data = json.loads(content)
    except ValueError:
        return False
    return isinstance(data, dict) and required.issubset(data)


def run_extraction(ctx: RunContext, plan: ExtractionPlan, log_dir: Path) -> list[ExtractionSample]:
    """Chạy CV mẫu qua server cho mọi model, mức song song và trạng thái grammar.

    Args:
        ctx: Ngữ cảnh chạy.
        plan: Kế hoạch đo.
        log_dir: Thư mục ghi log server.

    Returns:
        Mọi số đo.
    """
    root = ctx.repo.root
    fixtures = load_fixtures(root / plan.fixtures_dir)
    schema = load_schema(root / plan.schema)
    system = render_system_prompt((root / plan.prompt).read_text(encoding="utf-8"), schema)
    samples: list[ExtractionSample] = []
    for model_id in plan.models:
        model_path = require_verified(ctx.model(model_id), ctx.local.models_dir).path
        for parallel in plan.parallel:
            profile = ctx.runtime.profile("throughput").with_overrides(
                n_parallel=parallel, ctx_per_slot=plan.ctx_per_slot
            )
            launch = ServerLaunch(
                model_path=model_path,
                device=ctx.runtime.engine.device,
                profile=profile,
                seed=ctx.runtime.sampling.seed,
                log_path=log_dir / f"extract-{model_id}-np{parallel}.log",
            )
            with LlamaServer(ctx.binaries, launch) as server:
                for grammar in (True, False):
                    LOGGER.info("extract: %s np=%d grammar=%s", model_id, parallel, grammar)
                    run = _BatchRun(server.base_url, ctx, system, schema, parallel, grammar)
                    samples.extend(run.measure(model_id, _workload(fixtures, parallel)))
    return samples


@dataclass(frozen=True, slots=True)
class _BatchRun:
    """Một lô request gửi tới một server với cùng cấu hình grammar."""

    base_url: str
    ctx: RunContext
    system: str
    schema: Mapping
    parallel: int
    grammar: bool

    def measure(self, model_id: str, batch: list[CvFixture]) -> list[ExtractionSample]:
        """Gửi cả lô với số luồng bằng số slot và chuyển kết quả thành số đo."""
        requests = [
            ChatRequest(
                system=self.system,
                user=fixture.text,
                sampling=self.ctx.runtime.sampling,
                json_schema=self.schema if self.grammar else None,
                cache_prompt=True,
            )
            for fixture in batch
        ]
        with ThreadPoolExecutor(max_workers=self.parallel) as pool:
            results = list(pool.map(lambda request: chat(self.base_url, request), requests))
        required = required_keys(self.schema)
        return [
            self._to_sample(model_id, fixture, result, required)
            for fixture, result in zip(batch, results, strict=True)
        ]

    def _to_sample(
        self, model_id: str, fixture: CvFixture, result: ChatResult, required: frozenset[str]
    ) -> ExtractionSample:
        """Chuyển kết quả một request thành số đo."""
        timings = result.timings
        return ExtractionSample(
            model_id=model_id,
            fixture=fixture.name,
            language=fixture.language,
            length_class=fixture.length_class,
            parallel=self.parallel,
            grammar=self.grammar,
            prompt_tokens=timings.prompt_n,
            cached_tokens=timings.cache_n,
            output_tokens=timings.predicted_n,
            prefill_ms=timings.prompt_ms,
            decode_ms=timings.predicted_ms,
            wall_ms=result.wall_ms,
            truncated=result.truncated,
            valid_json=is_valid_output(result.content, required),
        )


def _workload(fixtures: list[CvFixture], parallel: int) -> list[CvFixture]:
    """Lặp danh sách CV đủ dài để mọi slot đều bận."""
    count = max(len(fixtures), parallel * ROUNDS_PER_SLOT)
    return [fixtures[index % len(fixtures)] for index in range(count)]

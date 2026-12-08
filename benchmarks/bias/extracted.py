"""Trích xuất văn bản của các vế phản thực bằng SLM thật (đo thiên lệch ở bước trích xuất)."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass

from screening_matching.ingestion.extractor import ExtractSettings, LlamaExtractor
from screening_matching.ingestion.ir import split_ir
from screening_matching.ingestion.pipeline import month_of
from screening_matching.ingestion.session import (
    Arm,
    embedding_service,
    llm_service,
    load_extraction_config,
    prepare_run,
)
from screening_matching.ingestion.validate import validate_output
from screening_matching.repro.run_context import RunContext

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TextJob:
    """Một văn bản cần trích xuất.

    Attributes:
        text: Văn bản CV.
        submitted_at: Thời điểm nộp (mốc "nay" để tính số năm).
    """

    text: str
    submitted_at: str

    @property
    def key(self) -> str:
        """Khóa theo nội dung (vế giống nhau chỉ trích xuất một lần)."""
        return hashlib.sha256(f"{self.submitted_at}\n{self.text}".encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class ExtractedIr:
    """Kết quả trích xuất một văn bản.

    Attributes:
        scoring: Scoring IR, ``None`` nếu output không hợp lệ.
        output_sha256: sha256 output thô.
    """

    scoring: dict[str, object] | None
    output_sha256: str


def extract_texts(
    ctx: RunContext, jobs: Iterable[TextJob], mode: str = "throughput"
) -> tuple[dict[str, ExtractedIr], str]:
    """Trích xuất các văn bản (bỏ trùng) bằng model và prompt mặc định của ``extraction.toml``.

    Args:
        ctx: Ngữ cảnh chạy.
        jobs: Văn bản.
        mode: Profile ``runtime.toml``: ``throughput`` (như vận hành) hoặc ``audit`` (tất định,
            để chênh lệch trong cặp chỉ do thuộc tính chứ không do batching/cache).

    Returns:
        (khóa văn bản → kết quả, nhãn arm).
    """
    unique = {job.key: job for job in jobs}
    config = load_extraction_config(ctx)
    profile = ctx.runtime.profile(mode)
    arm = Arm(config.model, mode, profile.n_parallel, config.prompt, grammar=True,
              cache_prompt=profile.cache_prompt)  # fmt: skip
    log_dir = ctx.repo.results / "logs"
    out: dict[str, ExtractedIr] = {}
    with embedding_service(ctx, log_dir) as embedder, llm_service(ctx, arm, log_dir) as url:
        prepared = prepare_run(ctx, arm, embedder)
        settings = ExtractSettings(
            system=prepared.system,
            schema=prepared.spec.schema,
            sampling=ctx.runtime.sampling,
            cache_prompt=arm.cache_prompt,
            workers=arm.parallel,
        )
        LOGGER.info("bias: trích xuất %d văn bản bằng %s", len(unique), arm.label)
        items = [(key, job.text) for key, job in unique.items()]
        for key, result in LlamaExtractor(url, settings).extract(items):
            job = unique[key]
            check = validate_output(result.content, prepared.spec.schema, job.text)
            scoring = None
            if check.valid and check.ir is not None:
                split = split_ir(check.ir, prepared.spec.normalizer, month_of(job.submitted_at))
                scoring = split.scoring
            digest = hashlib.sha256(result.content.encode()).hexdigest()
            out[key] = ExtractedIr(scoring, digest)
    return out, arm.label

"""Tóm tắt số đo trích xuất: token output, tỷ lệ hợp lệ, chi phí grammar (hàm thuần)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from benchmarks.capacity.extraction import ExtractionSample
from benchmarks.capacity.stats import mean, percentile, ratio


@dataclass(frozen=True, slots=True)
class OutputTokens:
    """Token output của một nhóm CV (model, ngôn ngữ, độ dài), khi bật grammar.

    Attributes:
        model_id: Model.
        language: Ngôn ngữ CV.
        length_class: Nhóm độ dài.
        samples: Số mẫu.
        mean_tokens: Trung bình token output.
        max_tokens: Token output lớn nhất.
    """

    model_id: str
    language: str
    length_class: str
    samples: int
    mean_tokens: float
    max_tokens: int


@dataclass(frozen=True, slots=True)
class GrammarCost:
    """So sánh TPOT khi bật và tắt grammar ở một mức song song (điểm nghẽn B5).

    Attributes:
        model_id: Model.
        parallel: Số slot.
        tpot_on_ms: TPOT trung vị khi bật grammar (ms/token).
        tpot_off_ms: TPOT trung vị khi tắt grammar.
        overhead: ``tpot_on / tpot_off - 1``.
        valid_on: Tỷ lệ output hợp lệ khi bật grammar.
        valid_off: Tỷ lệ output hợp lệ khi tắt grammar.
        truncated_on: Tỷ lệ output bị cắt khi bật grammar.
        cache_hit_on: Tỷ lệ token prompt lấy từ cache khi bật grammar.
    """

    model_id: str
    parallel: int
    tpot_on_ms: float
    tpot_off_ms: float
    overhead: float
    valid_on: float
    valid_off: float
    truncated_on: float
    cache_hit_on: float


def tpot_ms(sample: ExtractionSample) -> float:
    """Thời gian decode trung bình mỗi token output của một request.

    Args:
        sample: Số đo.

    Returns:
        ms/token; ``0.0`` nếu không có token output.
    """
    return sample.decode_ms / sample.output_tokens if sample.output_tokens else 0.0


def mean_output_tokens(samples: list[ExtractionSample]) -> dict[str, float]:
    """Token output trung bình mỗi CV theo model (grammar bật, bỏ mẫu bị cắt).

    Args:
        samples: Mọi số đo trích xuất.

    Returns:
        Ánh xạ model → token trung bình.
    """
    grouped: dict[str, list[float]] = defaultdict(list)
    for sample in samples:
        if sample.grammar and not sample.truncated:
            grouped[sample.model_id].append(float(sample.output_tokens))
    return {model_id: mean(values) for model_id, values in grouped.items()}


def output_tokens_by_group(samples: list[ExtractionSample]) -> list[OutputTokens]:
    """Token output theo (model, ngôn ngữ, độ dài) khi bật grammar.

    Args:
        samples: Mọi số đo trích xuất.

    Returns:
        Một dòng cho mỗi nhóm, sắp theo khóa nhóm.
    """
    grouped: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for sample in samples:
        if sample.grammar:
            key = (sample.model_id, sample.language, sample.length_class)
            grouped[key].append(sample.output_tokens)
    return [
        OutputTokens(
            model_id=model_id,
            language=language,
            length_class=length_class,
            samples=len(values),
            mean_tokens=mean([float(value) for value in values]),
            max_tokens=max(values),
        )
        for (model_id, language, length_class), values in sorted(grouped.items())
    ]


def grammar_costs(samples: list[ExtractionSample]) -> list[GrammarCost]:
    """So sánh bật/tắt grammar theo (model, số slot).

    Args:
        samples: Mọi số đo trích xuất.

    Returns:
        Một dòng cho mỗi (model, số slot) có đủ cả hai trạng thái.
    """
    grouped: dict[tuple[str, int, bool], list[ExtractionSample]] = defaultdict(list)
    for sample in samples:
        grouped[sample.model_id, sample.parallel, sample.grammar].append(sample)
    costs: list[GrammarCost] = []
    for model_id, parallel in sorted({(key[0], key[1]) for key in grouped}):
        on = grouped.get((model_id, parallel, True), [])
        off = grouped.get((model_id, parallel, False), [])
        if on and off:
            costs.append(_grammar_cost(model_id, parallel, on, off))
    return costs


def _grammar_cost(
    model_id: str, parallel: int, on: list[ExtractionSample], off: list[ExtractionSample]
) -> GrammarCost:
    """Tính một dòng so sánh grammar từ hai nhóm mẫu không rỗng."""
    tpot_on = percentile([tpot_ms(sample) for sample in on], 50)
    tpot_off = percentile([tpot_ms(sample) for sample in off], 50)
    prompt_total = sum(sample.prompt_tokens + sample.cached_tokens for sample in on)
    return GrammarCost(
        model_id=model_id,
        parallel=parallel,
        tpot_on_ms=tpot_on,
        tpot_off_ms=tpot_off,
        overhead=tpot_on / tpot_off - 1 if tpot_off else 0.0,
        valid_on=ratio(sum(sample.valid_json for sample in on), len(on)),
        valid_off=ratio(sum(sample.valid_json for sample in off), len(off)),
        truncated_on=ratio(sum(sample.truncated for sample in on), len(on)),
        cache_hit_on=ratio(sum(sample.cached_tokens for sample in on), prompt_total),
    )

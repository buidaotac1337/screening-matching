"""Mô phỏng sự kiện rời rạc luồng N–1 (SPEC §5.6): CV đến → parse → slot GPU → chuẩn hóa → ghi.

Mô hình:
- Parse và chuẩn hóa chạy trên CPU, coi như song song không giới hạn (24 lõi, ≤ 200 CV/giờ).
- Trích xuất chiếm một trong ``slots`` slot của llama-server; CV chờ khi hết slot (FIFO).
- Chấm điểm và ghi ``match_topk`` đi qua một writer duy nhất (SQLite một writer), FIFO.

Thời gian từng bước lấy mẫu có seed từ phân phối đo thật; module này không làm I/O.
"""

from __future__ import annotations

import heapq
import random
from dataclasses import dataclass

from benchmarks.capacity.stats import mean, percentile

PERCENTILES = (50, 95, 99)


@dataclass(frozen=True, slots=True)
class StageSamples:
    """Mẫu thời gian (ms) của từng bước, đo trên dữ liệu tổng hợp.

    Attributes:
        parse: Parse PDF/DOCX.
        extract: Thời gian phục vụ của một request trích xuất (prefill + decode).
        normalize: Kiểm, tách và chuẩn hóa IR.
        score_write: Chấm với mọi JD đang mở và ghi top-K.
    """

    parse: list[float]
    extract: list[float]
    normalize: list[float]
    score_write: list[float]


@dataclass(frozen=True, slots=True)
class Trace:
    """Dòng thời gian (ms, tính từ đầu kịch bản) của một CV.

    Attributes:
        arrival: Lúc đến.
        ready: Parse xong, bắt đầu chờ slot GPU.
        extract_start: Được slot.
        extract_done: Xong trích xuất.
        write_wait: Chờ writer.
        done: ``match_topk`` đã cập nhật.
    """

    arrival: float
    ready: float
    extract_start: float
    extract_done: float
    write_wait: float
    done: float


def poisson_arrivals(count: int, horizon_s: float, rng: random.Random) -> list[float]:
    """``count`` thời điểm đến (ms) phân bố đều trong ``horizon_s`` (Poisson có điều kiện).

    Args:
        count: Số CV.
        horizon_s: Độ dài khung (giây).
        rng: Bộ sinh có seed.

    Returns:
        Thời điểm tăng dần.
    """
    return sorted(rng.uniform(0.0, horizon_s * 1000.0) for _ in range(count))


def simulate(
    arrivals: list[float], samples: StageSamples, slots: int, rng: random.Random
) -> list[Trace]:
    """Chạy mô phỏng.

    Args:
        arrivals: Thời điểm đến (ms), tăng dần.
        samples: Mẫu thời gian từng bước.
        slots: Số slot GPU.
        rng: Bộ sinh có seed để lấy mẫu.

    Returns:
        Dòng thời gian từng CV, theo thứ tự đến.
    """
    free_at = [0.0] * slots
    staged: list[tuple[float, int, float, float, float]] = []
    for index, arrival in enumerate(arrivals):
        ready = arrival + rng.choice(samples.parse)
        slot_free = heapq.heappop(free_at)
        start = max(ready, slot_free)
        extract_done = start + rng.choice(samples.extract)
        heapq.heappush(free_at, extract_done)
        write_ready = extract_done + rng.choice(samples.normalize)
        staged.append((write_ready, index, ready, start, extract_done))
    traces: list[Trace | None] = [None] * len(arrivals)
    writer_free = 0.0
    for write_ready, index, ready, extract_start, extract_done in sorted(staged):
        start = max(write_ready, writer_free)
        writer_free = start + rng.choice(samples.score_write)
        traces[index] = Trace(
            arrivals[index], ready, extract_start, extract_done, start - write_ready, writer_free
        )
    return [trace for trace in traces if trace is not None]


def max_waiting(traces: list[Trace]) -> int:
    """Số CV chờ slot GPU cùng lúc lớn nhất.

    Args:
        traces: Kết quả mô phỏng.

    Returns:
        Độ dài hàng đợi lớn nhất.
    """
    events: list[tuple[float, int]] = []
    for trace in traces:
        if trace.extract_start > trace.ready:
            events += [(trace.ready, 1), (trace.extract_start, -1)]
    depth = peak = 0
    for _, delta in sorted(events):
        depth += delta
        peak = max(peak, depth)
    return peak


def summarize(traces: list[Trace]) -> dict[str, object]:
    """Phân vị độ trễ end-to-end và thời gian chờ.

    Args:
        traces: Kết quả mô phỏng.

    Returns:
        Số đo đã làm tròn.
    """
    e2e = [(t.done - t.arrival) / 1000.0 for t in traces]
    gpu_wait = [(t.extract_start - t.ready) / 1000.0 for t in traces]
    write_wait = [t.write_wait for t in traces]
    return {
        "cvs": len(traces),
        "makespan_s": round(max((t.done for t in traces), default=0.0) / 1000.0, 1),
        "e2e_s": {f"p{q}": round(percentile(e2e, q), 2) for q in PERCENTILES},
        "e2e_s_mean": round(mean(e2e), 2),
        "gpu_wait_s": {f"p{q}": round(percentile(gpu_wait, q), 2) for q in PERCENTILES},
        "write_wait_ms_p95": round(percentile(write_wait, 95), 2),
        "max_gpu_queue": max_waiting(traces),
    }


def stage_summary(samples: StageSamples) -> dict[str, dict[str, float]]:
    """Trung bình và p95 (ms) của từng bước.

    Args:
        samples: Mẫu.

    Returns:
        Bước → số đo.
    """
    stages = {
        "parse": samples.parse,
        "extract": samples.extract,
        "normalize": samples.normalize,
        "score_write": samples.score_write,
    }
    return {
        name: {
            "n": len(values),
            "mean_ms": round(mean(values), 2),
            "p95_ms": round(percentile(values, 95), 2),
        }
        for name, values in stages.items()
    }

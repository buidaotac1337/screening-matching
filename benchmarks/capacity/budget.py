"""Tính thông lượng CV/phút, chọn số slot và bảng ngân sách SPEC §10.3 (hàm thuần)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from benchmarks.capacity.batched import BatchedRow
from benchmarks.capacity.plan import BudgetParams
from benchmarks.capacity.vram import VramRow

S_PER_MIN: Final = 60.0
MIN_PER_H: Final = 60.0


@dataclass(frozen=True, slots=True)
class ThroughputPoint:
    """Thông lượng ước tính của một model ở một số slot.

    Attributes:
        model_id: Model.
        parallel: Số slot.
        cvs_per_min: CV/phút, quy đổi từ batched-bench theo số token output đo thực.
        decode_tps_per_sequence: Tốc độ decode mỗi request cảm nhận (token/giây).
        vram_free_mib: VRAM còn trống khi server chạy (KV f16); ``None`` nếu chưa đo.
        fits: ``True``/``False`` nếu đã đo VRAM, ``None`` nếu chưa có số đo.
    """

    model_id: str
    parallel: int
    cvs_per_min: float
    decode_tps_per_sequence: float
    vram_free_mib: int | None
    fits: bool | None


@dataclass(frozen=True, slots=True)
class Budget:
    """Bảng ngân sách thời gian với thông lượng ``cvs_per_min`` (SPEC §10.3).

    Attributes:
        model_id: Model.
        parallel: Số slot được chọn.
        cvs_per_min: Thông lượng R.
        daily_min: Thời gian xử lý CV mới một ngày (phút).
        window_cvs: Số CV trong cửa sổ T0.
        window_backfill_h: Thời gian backfill cửa sổ T0 (giờ).
        archive_backfill_h: Thời gian backfill toàn kho (giờ).
        lazy_per_jd_min: Thời gian trích xuất lazy cho một JD (phút).
        burst_h: Thời gian khi mọi JD đang mở cùng cần lazy (giờ).
    """

    model_id: str
    parallel: int
    cvs_per_min: float
    daily_min: float
    window_cvs: int
    window_backfill_h: float
    archive_backfill_h: float
    lazy_per_jd_min: float
    burst_h: float


def cvs_per_minute(row: BatchedRow, output_tokens: float) -> float:
    """Quy đổi một dòng batched-bench sang CV/phút.

    Thời gian decode được co giãn tuyến tính từ ``gen_tokens`` của lượt đo sang số token
    output thực của một CV; prefill giữ nguyên vì độ dài prompt đã chọn sát thực tế.

    Args:
        row: Dòng kết quả batched-bench.
        output_tokens: Số token output trung bình mỗi CV.

    Returns:
        Số CV/phút ở mức song song của dòng đó.

    Raises:
        ValueError: Nếu ``output_tokens`` không dương.
    """
    if output_tokens <= 0:
        msg = f"output_tokens phải dương, nhận {output_tokens}"
        raise ValueError(msg)
    seconds = row.prefill_s + row.decode_s * output_tokens / row.gen_tokens
    return row.parallel * S_PER_MIN / seconds


def throughput_points(
    rows: list[BatchedRow],
    output_tokens: dict[str, float],
    vram: list[VramRow],
    params: BudgetParams,
) -> list[ThroughputPoint]:
    """Ghép tốc độ với VRAM để có thông lượng theo (model, số slot).

    Args:
        rows: Kết quả batched-bench.
        output_tokens: Token output trung bình mỗi CV theo model (model thiếu thì bỏ qua).
        vram: Kết quả đo VRAM; chỉ dùng dòng KV ``f16``.
        params: Tham số ngân sách (dự phòng VRAM).

    Returns:
        Danh sách điểm thông lượng.
    """
    free_by_key = {
        (row.model_id, row.parallel): row.free_loaded_mib for row in vram if row.cache_type == "f16"
    }
    points: list[ThroughputPoint] = []
    for row in rows:
        tokens = output_tokens.get(row.model_id)
        if tokens is None:
            continue
        key = (row.model_id, row.parallel)
        measured = key in free_by_key
        free = free_by_key.get(key)
        points.append(
            ThroughputPoint(
                model_id=row.model_id,
                parallel=row.parallel,
                cvs_per_min=cvs_per_minute(row, tokens),
                decode_tps_per_sequence=row.decode_tps_per_sequence,
                vram_free_mib=free,
                fits=(free is not None and free >= params.vram_reserve_mib) if measured else None,
            )
        )
    return points


def recommend_parallel(
    points: list[ThroughputPoint], model_id: str, near_max_fraction: float
) -> ThroughputPoint | None:
    """Chọn số slot nhỏ nhất đạt ``near_max_fraction`` thông lượng cao nhất và vừa VRAM.

    Điểm chưa đo VRAM (``fits is None``) vẫn được xét; điểm đo là không vừa thì bị loại.

    Args:
        points: Điểm thông lượng của mọi model.
        model_id: Model cần chọn.
        near_max_fraction: Tỷ lệ trong ``(0, 1]``.

    Returns:
        Điểm được chọn, hoặc ``None`` nếu không có điểm hợp lệ.
    """
    candidates = [p for p in points if p.model_id == model_id and p.fits is not False]
    if not candidates:
        return None
    best = max(point.cvs_per_min for point in candidates)
    good = [p for p in candidates if p.cvs_per_min >= near_max_fraction * best]
    return min(good, key=lambda point: point.parallel)


def build_budget(point: ThroughputPoint, params: BudgetParams) -> Budget:
    """Tính bảng ngân sách §10.3 từ thông lượng đã chọn.

    Args:
        point: Điểm thông lượng được chọn.
        params: Khối lượng công việc.

    Returns:
        Bảng ngân sách.
    """
    rate = point.cvs_per_min
    window_cvs = min(params.window_months * params.monthly_cvs, params.archive_cvs)
    lazy_min = params.lazy_cap_per_jd / rate
    return Budget(
        model_id=point.model_id,
        parallel=point.parallel,
        cvs_per_min=rate,
        daily_min=params.daily_cvs / rate,
        window_cvs=window_cvs,
        window_backfill_h=window_cvs / rate / MIN_PER_H,
        archive_backfill_h=params.archive_cvs / rate / MIN_PER_H,
        lazy_per_jd_min=lazy_min,
        burst_h=params.open_jds * lazy_min / MIN_PER_H,
    )

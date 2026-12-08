"""Kịch bản demo "Một ngày làm việc" (SPEC §4L): cấu hình và dòng thời gian, tái lập theo seed.

Module thuần: chỉ dựng danh sách hành động theo giờ mô phỏng. Việc thực thi nằm ở ``session``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from screening_matching.config.toml_io import read_toml
from screening_matching.typed_mapping import get_float, get_int, get_str, get_table

CV_ARRIVED: Final = "cv_arrived"
JD_OPENED: Final = "jd_opened"
WEIGHTS_CHANGED: Final = "weights_changed"
HOUR_S: Final = 3600.0


@dataclass(frozen=True, slots=True)
class OneDaySettings:
    """Tham số kịch bản.

    Attributes:
        new_cvs: Số CV mới trong ngày.
        arrivals_start_h: Giờ (tính từ lúc bắt đầu) CV đầu tiên có thể đến.
        arrivals_end_h: Giờ CV cuối cùng có thể đến.
        jd_open_h: Giờ mở JD mới.
        weights_change_h: Giờ đổi trọng số chấm điểm.
        weights: Trọng số mới.
    """

    new_cvs: int
    arrivals_start_h: float
    arrivals_end_h: float
    jd_open_h: float
    weights_change_h: float
    weights: dict[str, float]


@dataclass(frozen=True, slots=True)
class DemoConfig:
    """Toàn bộ ``configs/demo.toml``.

    Attributes:
        seed: Seed của kịch bản.
        work_db: Bản sao DB chính.
        state_db: Trạng thái BPMN.
        origin: Giờ mô phỏng lúc bắt đầu.
        speed: Giây mô phỏng trên mỗi giây thật.
        replay_rate_cv_per_min: Năng lực GPU giả lập ở chế độ replay.
        unextracted_share: Tỷ lệ CV kho cũ bị xóa IR trên bản sao.
        one_day: Kịch bản mặc định.
    """

    seed: int
    work_db: str
    state_db: str
    origin: datetime
    speed: float
    replay_rate_cv_per_min: float
    unextracted_share: float
    one_day: OneDaySettings


def load_demo_config(configs: Path) -> DemoConfig:
    """Đọc cấu hình demo.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Cấu hình.
    """
    root = read_toml(configs / "demo.toml")
    day = get_table(root, "one_day")
    weights = get_table(day, "weights")
    return DemoConfig(
        seed=get_int(root, "seed"),
        work_db=get_str(root, "work_db"),
        state_db=get_str(root, "state_db"),
        origin=datetime.fromisoformat(get_str(root, "origin")),
        speed=get_float(root, "speed"),
        replay_rate_cv_per_min=get_float(root, "replay_rate_cv_per_min"),
        unextracted_share=get_float(root, "unextracted_share"),
        one_day=OneDaySettings(
            new_cvs=get_int(day, "new_cvs"),
            arrivals_start_h=get_float(day, "arrivals_start_h"),
            arrivals_end_h=get_float(day, "arrivals_end_h"),
            jd_open_h=get_float(day, "jd_open_h"),
            weights_change_h=get_float(day, "weights_change_h"),
            weights={name: get_float(weights, name) for name in weights},
        ),
    )


@dataclass(frozen=True, slots=True)
class Action:
    """Một hành động của kịch bản.

    Attributes:
        at_s: Giây mô phỏng tính từ lúc bắt đầu.
        kind: ``cv_arrived``, ``jd_opened`` hoặc ``weights_changed``.
        ref: Mã CV/JD (rỗng với đổi trọng số).
    """

    at_s: float
    kind: str
    ref: str


@dataclass(frozen=True, slots=True)
class OneDayPlan:
    """Kịch bản đã dựng.

    Attributes:
        actions: Hành động theo thời gian tăng dần.
        new_cvs: CV mới (để chuẩn bị DB).
        flaky_cv: CV lỗi tạm thời đến hết retry (dead-letter, rồi retry tay).
        broken_cv: CV lỗi nghiệp vụ (boundary error → xử lý thủ công).
        jd_id: JD được mở.
    """

    actions: tuple[Action, ...]
    new_cvs: tuple[str, ...]
    flaky_cv: str
    broken_cv: str
    jd_id: str


def one_day(cv_pool: list[str], jds: list[str], settings: OneDaySettings, seed: int) -> OneDayPlan:
    """Dựng kịch bản "Một ngày làm việc".

    Hai CV đến sớm nhất là CV lỗi giả lập, để bước 6 hiện ra ngay đầu demo.

    Args:
        cv_pool: CV lớp T có file gốc và ground truth.
        jds: JD đang mở.
        settings: Tham số.
        seed: Seed.

    Returns:
        Kịch bản.

    Raises:
        ValueError: Nếu không đủ CV hoặc không có JD.
    """
    minimum = 2
    count = max(settings.new_cvs, minimum)
    if len(cv_pool) < count or not jds:
        msg = f"cần ≥{count} CV có file gốc và ít nhất một JD đang mở"
        raise ValueError(msg)
    rng = random.Random(seed)  # noqa: S311 — kịch bản có seed, không dùng cho mật mã
    chosen = rng.sample(sorted(cv_pool), count)
    low, high = settings.arrivals_start_h * HOUR_S, settings.arrivals_end_h * HOUR_S
    times = sorted(rng.uniform(low, high) for _ in chosen)
    jd_id = rng.choice(sorted(jds))
    actions = [Action(at, CV_ARRIVED, cv) for at, cv in zip(times, chosen, strict=True)]
    actions.append(Action(settings.jd_open_h * HOUR_S, JD_OPENED, jd_id))
    actions.append(Action(settings.weights_change_h * HOUR_S, WEIGHTS_CHANGED, ""))
    ordered = tuple(sorted(actions, key=lambda item: (item.at_s, item.kind, item.ref)))
    return OneDayPlan(ordered, tuple(sorted(chosen)), chosen[0], chosen[1], jd_id)

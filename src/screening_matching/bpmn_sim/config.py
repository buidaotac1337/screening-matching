"""Đọc ``configs/scheduler.toml``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.typed_mapping import get_float, get_int, get_str, get_str_list, get_table


@dataclass(frozen=True, slots=True)
class EngineSettings:
    """Khóa job, retry và timeout.

    Attributes:
        state_db: File trạng thái (tương đối với repo).
        lock_duration_s: Thời hạn khóa job.
        default_retries: Số lần thử mặc định.
        retry_timeout_s: Chờ trước lần thử lại.
        http_timeout_s: Timeout HTTP của worker.
    """

    state_db: str
    lock_duration_s: int
    default_retries: int
    retry_timeout_s: int
    http_timeout_s: float


@dataclass(frozen=True, slots=True)
class TopicSettings:
    """Thứ tự ưu tiên hàng đợi GPU và số slot.

    Attributes:
        extract_priority: Topic trích xuất, ưu tiên giảm dần.
        extract_slots: Số job trích xuất chạy cùng lúc tối đa.
        other: Topic không dùng GPU.
    """

    extract_priority: tuple[str, ...]
    extract_slots: int
    other: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RecruiterPolicy:
    """Chính sách của recruiter mock.

    Attributes:
        seed: Seed cho các quyết định ngẫu nhiên.
        approve_top_n: Số ứng viên đầu shortlist được duyệt.
        override_rate: Xác suất ghi đè.
        override_reasons: Lý do ghi đè (bắt buộc có).
    """

    seed: int
    approve_top_n: int
    override_rate: float
    override_reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SchedulerConfig:
    """Toàn bộ ``scheduler.toml``.

    Attributes:
        engine: Khóa, retry, timeout.
        topics: Hàng đợi.
        recruiter: Recruiter mock.
    """

    engine: EngineSettings
    topics: TopicSettings
    recruiter: RecruiterPolicy


def load_scheduler_config(configs: Path) -> SchedulerConfig:
    """Đọc cấu hình bộ lập lịch.

    Args:
        configs: Thư mục ``configs/``.

    Returns:
        Cấu hình.
    """
    root = read_toml(configs / "scheduler.toml")
    engine, topics = get_table(root, "engine"), get_table(root, "topics")
    recruiter = get_table(root, "recruiter")
    return SchedulerConfig(
        engine=EngineSettings(
            state_db=get_str(engine, "state_db"),
            lock_duration_s=get_int(engine, "lock_duration_s"),
            default_retries=get_int(engine, "default_retries"),
            retry_timeout_s=get_int(engine, "retry_timeout_s"),
            http_timeout_s=get_float(engine, "http_timeout_s"),
        ),
        topics=TopicSettings(
            extract_priority=get_str_list(topics, "extract_priority"),
            extract_slots=get_int(topics, "extract_slots"),
            other=get_str_list(topics, "other"),
        ),
        recruiter=RecruiterPolicy(
            seed=get_int(recruiter, "seed"),
            approve_top_n=get_int(recruiter, "approve_top_n"),
            override_rate=get_float(recruiter, "override_rate"),
            override_reasons=get_str_list(recruiter, "override_reasons"),
        ),
    )

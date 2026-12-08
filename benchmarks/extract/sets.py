"""Golden set, tập dev và cấu hình đánh giá từ ``configs/eval.toml``."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.toml_io import read_toml
from screening_matching.gen.build import t_cv_id
from screening_matching.typed_mapping import get_int, get_list, get_str, get_table


@dataclass(frozen=True, slots=True)
class EvalConfig:
    """Nội dung ``configs/eval.toml``.

    Attributes:
        golden_first: Chỉ số CV lớp T đầu tiên của golden set.
        golden_count: Kích thước golden set.
        dev_after: Tập dev bắt đầu sau chỉ số này.
        dev_per_language: Số CV mỗi ngôn ngữ trong tập dev.
        ablation_cvs: Số CV mỗi arm ablation.
        ablation_parallel: Các mức song song của ablation.
        bakeoff_models: Model tham gia bake-off.
        bakeoff_parallel: Số slot khi chạy bake-off.
        repro_runs: Số lần lặp golden set.
        repro_parallel: Số slot của chế độ throughput khi kiểm tái lập.
    """

    golden_first: int
    golden_count: int
    dev_after: int
    dev_per_language: int
    ablation_cvs: int
    ablation_parallel: tuple[int, ...]
    bakeoff_models: tuple[str, ...]
    bakeoff_parallel: int
    repro_runs: int
    repro_parallel: int


def load_eval_config(path: Path) -> EvalConfig:
    """Đọc ``eval.toml``.

    Args:
        path: File cấu hình.

    Returns:
        Cấu hình.
    """
    root = read_toml(path)
    golden, dev = get_table(root, "golden"), get_table(root, "dev")
    ablation, bakeoff = get_table(root, "ablation"), get_table(root, "bakeoff")
    repro = get_table(root, "repro")
    return EvalConfig(
        golden_first=get_int(golden, "first"),
        golden_count=get_int(golden, "count"),
        dev_after=get_int(dev, "after"),
        dev_per_language=get_int(dev, "per_language"),
        ablation_cvs=get_int(ablation, "cvs"),
        ablation_parallel=tuple(int(str(v)) for v in get_list(ablation, "parallel")),
        bakeoff_models=tuple(str(v) for v in get_list(bakeoff, "models")),
        bakeoff_parallel=get_int(bakeoff, "parallel"),
        repro_runs=get_int(repro, "runs"),
        repro_parallel=get_int(repro, "throughput_parallel"),
    )


def golden_ids(config: EvalConfig) -> list[str]:
    """Mã CV của golden set.

    Args:
        config: Cấu hình đánh giá.

    Returns:
        Mã CV theo thứ tự.
    """
    start = config.golden_first
    return [t_cv_id(index) for index in range(start, start + config.golden_count)]


def dev_ids(conn: sqlite3.Connection, config: EvalConfig) -> list[str]:
    """Tập dev chia đều VN/EN, xen kẽ hai ngôn ngữ để mọi tập con đầu cũng cân bằng.

    Args:
        conn: Kết nối (đọc ngôn ngữ từ ground truth).
        config: Cấu hình đánh giá.

    Returns:
        Mã CV.
    """
    by_lang: dict[str, list[str]] = {"vi": [], "en": []}
    rows = conn.execute(
        "SELECT cv_id, profile_json FROM gt_cv_profile WHERE cv_id LIKE 'cv-t-%'"
        " AND cv_id > ? ORDER BY cv_id",
        (t_cv_id(config.dev_after),),
    )
    for cv_id, profile_json in rows:
        lang = get_str(json.loads(profile_json), "lang")
        bucket = by_lang.setdefault(lang, [])
        if len(bucket) < config.dev_per_language:
            bucket.append(cv_id)
        if all(len(items) >= config.dev_per_language for items in by_lang.values()):
            break
    pairs = zip(by_lang["vi"], by_lang["en"], strict=False)
    return [cv_id for pair in pairs for cv_id in pair]

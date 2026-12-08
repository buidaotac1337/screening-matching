"""Nạp IR oracle cho các CV lớp S (và hard negative) vào ``ir_scoring`` (SPEC §4A, §5.3).

Chạy sau ``gen-data``: ``uv run poe oracle-ir``. IR oracle đi qua cùng bước chuẩn hóa và tách
danh tính như IR trích xuất; ``norm_key`` dựng từ hash bộ sinh thay cho ``extract_key``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from pathlib import Path
from typing import Final

from screening_matching.config.paths import find_repo_root
from screening_matching.console import setup_cli_logging
from screening_matching.gen.model import profile_from_dict
from screening_matching.gen.oracle_ir import ORACLE_RUN_ID, oracle_raw_ir
from screening_matching.ingestion.ir import split_ir
from screening_matching.ingestion.keys import norm_key
from screening_matching.ingestion.pipeline import month_of
from screening_matching.ingestion.store import IrRecord, save_ir
from screening_matching.repro.hashing import combine_keys
from screening_matching.skills.config import build_normalizer
from screening_matching.skills.normalizer import SkillNormalizer
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
COMMIT_EVERY: Final = 5000
DEFAULT_PREFIXES: Final = ("cv-s-", "cv-h-")


def load_oracle(
    conn: sqlite3.Connection, configs: Path, prefixes: tuple[str, ...] = DEFAULT_PREFIXES
) -> int:
    """Ghi IR oracle cho mọi CV có mã bắt đầu bằng một trong ``prefixes``.

    Args:
        conn: Kết nối ghi.
        configs: Thư mục ``configs/``.
        prefixes: Tiền tố mã CV cần nạp.

    Returns:
        Số CV đã ghi.
    """
    normalizer, digest = build_normalizer(configs, None)
    written = 0
    rows = conn.execute(
        "SELECT cv_id, profile_json, generator_sha256 FROM gt_cv_profile ORDER BY cv_id"
    ).fetchall()
    for cv_id, profile_json, generator_sha in rows:
        if not cv_id.startswith(prefixes):
            continue
        save_ir(
            conn,
            oracle_record(cv_id, json.loads(profile_json), normalizer, (generator_sha, digest)),
        )
        written += 1
        if written % COMMIT_EVERY == 0:
            conn.commit()
            LOGGER.info("oracle: %d CV", written)
    conn.commit()
    return written


def oracle_record(
    cv_id: str, profile_json: dict[str, object], normalizer: SkillNormalizer, keys: tuple[str, str]
) -> IrRecord:
    """IR oracle đã chuẩn hóa của một CV.

    Args:
        cv_id: Mã CV.
        profile_json: Hồ sơ ground truth.
        normalizer: Bộ chuẩn hóa (không cần embedding: kỹ năng dùng tên chuẩn).
        keys: (hash bộ sinh, hash cấu hình chuẩn hóa).

    Returns:
        Bản ghi IR.
    """
    profile = profile_from_dict(profile_json)
    raw = oracle_raw_ir(profile, normalizer.taxonomy)
    split = split_ir(raw, normalizer, month_of(profile.submitted_at))
    generator_sha, digest = keys
    return IrRecord(
        doc_id=cv_id,
        norm_key=norm_key(combine_keys(ORACLE_RUN_ID, generator_sha), digest),
        run_id=ORACLE_RUN_ID,
        scoring=split.scoring,
        identity=None,
    )


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    args = parser.parse_args()
    repo = find_repo_root()
    conn = connect(repo.root / args.db)
    try:
        count = load_oracle(conn, repo.configs)
    finally:
        conn.close()
    LOGGER.info("đã ghi IR oracle cho %d CV", count)


if __name__ == "__main__":
    main()

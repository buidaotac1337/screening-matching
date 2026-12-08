"""Sinh ``docs/DESIGN_DRAFT.md`` từ manifest, telemetry và ``benchmarks/results`` (SPEC §6).

Chạy: ``uv run poe design-draft``. Mọi số liệu đọc từ kết quả đo; mục chưa đo ghi rõ lệnh cần chạy.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from benchmarks.report.md import Results
from benchmarks.report.sections_arch import architecture, data_schema
from benchmarks.report.sections_meta import fairness, hardware, spec_section
from benchmarks.report.sections_perf import (
    batch_and_ingest,
    budget,
    extraction_throughput,
    online_latency,
)
from benchmarks.report.sections_quality import extraction_quality, matching_quality
from screening_matching.config.paths import find_repo_root
from screening_matching.config.toml_io import read_toml
from screening_matching.console import setup_cli_logging
from screening_matching.telemetry import TELEMETRY_FILE
from screening_matching.typed_mapping import get_str

LOGGER = logging.getLogger(__name__)


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    repo = find_repo_root()
    results = Results(repo.results)
    model = get_str(read_toml(repo.configs / "extraction.toml"), "model")
    sections = [
        "# Bản thiết kế nháp: CV–JD Screening & Matching",
        f"> **Sinh tự động** bởi `docs/build_design_draft.py` lúc "
        f"{datetime.now(tz=UTC):%Y-%m-%d %H:%M} UTC. Không sửa tay; sửa code sinh hoặc chạy lại "
        "benchmark. Dữ liệu: **tổng hợp** (không có CV thật).",
        architecture(),
        data_schema(repo.configs, repo.data / "mock_db.sqlite"),
        "## 3. Độ chính xác",
        extraction_quality(results),
        matching_quality(results),
        "## 4. Hiệu năng",
        extraction_throughput(results),
        budget(results, model),
        online_latency(results),
        batch_and_ingest(results, repo.root),
        fairness(results),
        hardware(results, repo.configs / "manifest.json", repo.root / TELEMETRY_FILE),
        "## 7. Integration checklist và rủi ro",
        spec_section(repo.root / "SPEC.md", 7),
        spec_section(repo.root / "SPEC.md", 9),
    ]
    out = repo.root / "docs" / "DESIGN_DRAFT.md"
    out.write_bytes(("\n\n".join(sections).rstrip() + "\n").encode("utf-8"))
    LOGGER.info("ghi %s", out)


if __name__ == "__main__":
    main()

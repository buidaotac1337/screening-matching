"""Test đọc CV mẫu, ghi/đọc số đo thô và đo FTS5 trên kho nhỏ."""

from __future__ import annotations

from pathlib import Path

from benchmarks.capacity.fixtures import load_fixtures
from benchmarks.capacity.fts import build_query, run_fts
from benchmarks.capacity.plan import FtsPlan
from benchmarks.capacity.results_io import read_records, to_records, vram_row, write_json
from benchmarks.capacity.vram import VramRow
from screening_matching.config.paths import find_repo_root
from screening_matching.ingestion.prompt import render_system_prompt, required_keys

REPO = find_repo_root()


def test_fixtures_cover_both_languages_and_lengths() -> None:
    """CV mẫu có đủ vi/en và ngắn/trung vị/dài."""
    fixtures = load_fixtures(REPO.root / "benchmarks" / "fixtures" / "cv")
    pairs = {(f.language, f.length_class) for f in fixtures}
    assert pairs == {(lang, size) for lang in ("vi", "en") for size in ("short", "median", "long")}


def test_render_system_prompt_is_stable() -> None:
    """Schema được chèn gọn và ổn định bất kể thứ tự khóa."""
    first = render_system_prompt("S: {schema}", {"b": 1, "a": "Việt"})
    second = render_system_prompt("S: {schema}", {"a": "Việt", "b": 1})
    assert first == second == 'S: {"a":"Việt","b":1}'
    assert required_keys({"required": ["x", 1]}) == frozenset({"x"})


def test_vram_rows_round_trip_through_json(tmp_path: Path) -> None:
    """Số đo VRAM ghi ra JSON rồi đọc lại không đổi, kể cả giá trị ``None``."""
    rows = [
        VramRow("m", 1, 6144, "f16", 16000, 900, 6900, 5800, started=True),
        VramRow("m", 8, 6144, "f16", 16000, 900, None, None, started=False),
    ]
    path = tmp_path / "vram.json"
    write_json(path, to_records(list(rows)))
    assert [vram_row(item) for item in read_records(path)] == rows


def test_build_query_quotes_and_deduplicates() -> None:
    """Truy vấn FTS5 ghép OR, đặt từ trong ngoặc kép, bỏ từ lặp."""
    assert build_query(["a", "b", "a"]) == '"a" OR "b"'


def test_run_fts_on_small_corpus(tmp_path: Path) -> None:
    """Đo FTS5 trên kho nhỏ trả số liệu hợp lý và dọn file tạm."""
    plan = FtsPlan(
        documents=500,
        words_per_document=20,
        vocabulary_size=100,
        queries=10,
        terms_per_query=3,
        top_k=50,
        seed=1,
    )
    result = run_fts(plan, tmp_path)
    assert result.queries == 10
    assert 0 < result.mean_hits <= 50
    assert result.p50_ms <= result.p99_ms <= result.max_ms
    assert not list(tmp_path.glob("fts_probe.sqlite*"))

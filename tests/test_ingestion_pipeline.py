"""Kiểm tra pipeline parse → trích xuất → chuẩn hóa → ghi với bộ trích xuất giả, và IR oracle."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from benchmarks.extract.accuracy import evaluate, load_truth
from screening_matching.config.paths import find_repo_root
from screening_matching.config.runtime import SamplingParams
from screening_matching.gen.model import profile_from_dict
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.oracle_ir import oracle_raw_ir
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.ingestion.extractor import ExtractSettings, LlamaExtractor
from screening_matching.ingestion.keys import ExtractIdentity
from screening_matching.ingestion.pipeline import RunSpec, extract_all, load_documents
from screening_matching.ingestion.prompt import load_schema
from screening_matching.llm.client import ChatRequest, ChatResult, Timings
from screening_matching.skills.config import build_normalizer
from screening_matching.typed_mapping import Mapping
from tests.gen_helpers import fonts_available, run_generation

SAMPLING = SamplingParams(temperature=0.0, top_p=1.0, top_k=1, seed=1, max_tokens=64)


@dataclass(frozen=True)
class OracleExtractor:
    """Bộ trích xuất giả trả IR thô dựng từ ground truth."""

    outputs: dict[str, str]

    def extract(self, items: list[tuple[str, str]]) -> Iterator[tuple[str, ChatResult]]:
        """Trả output dựng sẵn cho từng CV."""
        for doc_id, _ in items:
            yield doc_id, _result(self.outputs[doc_id])


def _result(content: str) -> ChatResult:
    """Kết quả chat giả."""
    return ChatResult(content, "stop", Timings(100, 10.0, 50, 100.0, 900), 120.0)


@dataclass
class ListSink:
    """Telemetry giữ trong bộ nhớ."""

    records: list[dict[str, object]] = field(default_factory=list)

    def write(self, record: dict[str, object]) -> None:
        """Giữ bản ghi."""
        self.records.append(record)


def _spec(run_id: str, sink: ListSink | None = None) -> RunSpec:
    """Cấu hình lần chạy cho test."""
    repo = find_repo_root()
    normalizer, digest = build_normalizer(repo.configs, None)
    identity = ExtractIdentity("m", "Q4_K_M", "p", "s", SAMPLING, "c", "audit")
    schema = load_schema(repo.configs / "ir_schema.json")
    return RunSpec(run_id, "h", identity, schema, normalizer, digest, 2, "m", 1, sink)


def test_pipeline_writes_runs_ir_and_vault(tmp_path: Path) -> None:
    """IR hoàn hảo đi qua pipeline cho F1 kỹ năng = 1 và ghi đủ các bảng; chạy lại là append."""
    if not fonts_available():
        pytest.skip("cần font Arial để render PDF lớp T")
    conn, _, _ = run_generation(tmp_path, GenerationPlan(0, 6, 1, 6))
    taxonomy = _spec("x").normalizer.taxonomy
    outputs = {
        cv_id: json.dumps(oracle_raw_ir(profile_from_dict(json.loads(text)), taxonomy))
        for cv_id, text in conn.execute(
            "SELECT cv_id, profile_json FROM gt_cv_profile WHERE cv_id LIKE 'cv-t-%'"
        )
    }
    docs = load_documents(conn, tmp_path, sorted(outputs))
    extract_all(conn, OracleExtractor(outputs), _spec("run-1"), docs)
    sink = ListSink()
    outcomes = extract_all(conn, OracleExtractor(outputs), _spec("run-2", sink), docs)
    assert all(item.valid for item in outcomes)
    runs = conn.execute("SELECT COUNT(*) FROM extraction_runs").fetchone()[0]
    stages = conn.execute("SELECT COUNT(DISTINCT stage) FROM stage_state").fetchone()[0]
    vault = conn.execute(
        "SELECT COUNT(*) FROM identity_vault WHERE doc_id LIKE 'cv-t-%' AND full_name IS NOT NULL"
    ).fetchone()[0]
    predictions: dict[str, Mapping | None] = {
        row[0]: json.loads(row[1]) for row in conn.execute("SELECT doc_id, ir_json FROM ir_scoring")
    }
    result = evaluate(predictions, load_truth(conn, sorted(outputs)))
    conn.close()
    assert runs == 12
    assert stages == 3
    assert vault == 6
    overall = result["overall"]
    assert isinstance(overall, dict)
    assert overall["skills"]["f1"] == 1.0
    assert overall["years_accuracy"] == 1.0
    assert len(sink.records) == len(outputs)
    record = sink.records[0]
    assert record["gen_ai.usage.input_tokens"] == 1000
    assert record["input_tokens_cached"] == 900
    names = [json.loads(text)["identity"]["full_name"] for text in outputs.values()]
    assert not any(name in json.dumps(sink.records, ensure_ascii=False) for name in names)


def test_llama_extractor_sends_one_request_per_cv() -> None:
    """Mỗi CV một request, cùng system prompt; kết quả gắn đúng mã CV."""
    seen: list[ChatRequest] = []

    def send(_: str, request: ChatRequest) -> ChatResult:
        seen.append(request)
        return _result(request.user.upper())

    settings = ExtractSettings("SYS", None, SAMPLING, cache_prompt=True, workers=3)
    results = dict(LlamaExtractor("http://x", settings, send).extract([("a", "x"), ("b", "y")]))
    assert {key: value.content for key, value in results.items()} == {"a": "X", "b": "Y"}
    assert {request.system for request in seen} == {"SYS"}


def test_oracle_ir_matches_ground_truth_skills(tmp_path: Path) -> None:
    """IR oracle lớp S có đúng tập kỹ năng của ground truth và không chứa danh tính."""
    conn, summary, _ = run_generation(tmp_path, GenerationPlan(15, 0, 1, 15))
    written = load_oracle(conn, find_repo_root().configs)
    rows = conn.execute(
        "SELECT i.ir_json, g.profile_json FROM ir_scoring i JOIN gt_cv_profile g"
        " ON g.cv_id = i.doc_id"
    ).fetchall()
    conn.close()
    assert written == summary.cvs["s"] + summary.cvs["h"] == len(rows)
    for ir_json, profile_json in rows:
        assert set(json.loads(ir_json)["skills"]) == set(json.loads(profile_json)["skills"])
        assert "Họ" not in ir_json

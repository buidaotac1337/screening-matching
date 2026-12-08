"""Kiểm tra chỉ mục FTS theo thứ tự thời gian, phễu 1–N, N–1 và đợt M–N trên dữ liệu nhỏ."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from screening_matching.config.paths import find_repo_root
from screening_matching.gen.oracle_cli import load_oracle
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.matching.batch import run_batch
from screening_matching.matching.config import FtsConfig
from screening_matching.matching.env import load_env
from screening_matching.matching.features import load_open_jds
from screening_matching.matching.fts import SectionSplitter, build_query
from screening_matching.matching.funnel import run_funnel
from screening_matching.matching.n1 import match_cv
from tests.gen_helpers import run_generation

CV_TEXT = """Nguyễn Văn A
Email: a@example.com
KINH NGHIỆM LÀM VIỆC
Java Developer | Alpha JSC
- Dùng C++ và .NET
HỌC VẤN
Đại học Mẫu
KỸ NĂNG
Java, Spring Boot"""


def test_splitter_drops_identity_and_education() -> None:
    """Không index khối đầu (danh tính) và mục học vấn; giữ kinh nghiệm và kỹ năng."""
    env = load_env(find_repo_root())
    kept = SectionSplitter(env.config.fts).searchable(CV_TEXT)
    assert "Nguyễn" not in kept
    assert "example.com" not in kept
    assert "Đại học" not in kept
    assert "Alpha JSC" in kept
    assert "Spring Boot" in kept


def test_query_uses_symbol_tokens_and_aliases() -> None:
    """Truy vấn mở rộng bằng alias và đổi ký hiệu giống lúc index."""
    env = load_env(find_repo_root())
    query = build_query(["cpp", "dotnet"], env.taxonomy, env.symbols)
    assert '"cpp"' in query
    assert '"dotnet"' in query
    assert " OR " in query


def test_funnel_writes_topk_and_respects_window(tmp_path: Path) -> None:
    """Phễu ghi top-K kèm thành phần; CV ngoài cửa sổ T0 không vào top-K."""
    conn, _, _ = run_generation(tmp_path, GenerationPlan(120, 0, 1, 120))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    env = load_env(repo)
    small = replace(env.config.funnel, store_k=20)
    env = replace(env, config=replace(env.config, funnel=small))
    env.indexer().rebuild(conn)
    order = conn.execute("SELECT doc_id FROM fts_order ORDER BY fts_rowid").fetchall()
    dates = [
        conn.execute("SELECT submitted_at FROM documents WHERE doc_id = ?", row).fetchone()[0]
        for row in order
    ]
    assert dates == sorted(dates)
    reports = run_funnel(conn, env, load_open_jds(conn))
    rows = conn.execute(
        "SELECT m.jd_id, m.components_json, d.submitted_at FROM match_topk m"
        " JOIN documents d ON d.doc_id = m.cv_id"
    ).fetchall()
    assert rows
    assert all(len(r.stored) <= 20 for r in reports)
    assert {"must_have", "evidence", "missing_must"} <= set(json.loads(rows[0][1]))
    assert min(row[2] for row in rows) >= "2024-12-01"
    conn.close()


def test_n1_and_assignment_batch(tmp_path: Path) -> None:
    """N–1 trả điểm với mọi JD đang mở; đợt M–N không vượt sức chứa JD."""
    conn, _, _ = run_generation(tmp_path, GenerationPlan(80, 0, 1, 80))
    repo = find_repo_root()
    load_oracle(conn, repo.configs)
    env = load_env(repo)
    env.indexer().rebuild(conn)
    run_funnel(conn, env, load_open_jds(conn), include_archive=True)
    matches = match_cv(conn, env, "cv-s-0000001", write=True)
    assert len(matches) == len(load_open_jds(conn))
    assert [m.score for m in matches] == sorted((m.score for m in matches), reverse=True)
    _, solution = run_batch(conn, env.config.assignment)
    per_jd = conn.execute(
        "SELECT a.jd_id, COUNT(*), MAX(j.cap) FROM assignments a"
        " JOIN jd_requirements j USING (jd_id) GROUP BY a.jd_id"
    ).fetchall()
    conn.close()
    assert solution.pairs
    assert all(count <= cap for _, count, cap in per_jd)


def test_fts_config_type() -> None:
    """Cấu hình tách mục đọc được từ matching.toml."""
    config = load_env(find_repo_root()).config.fts
    assert isinstance(config, FtsConfig)
    assert "education" in config.skip_sections

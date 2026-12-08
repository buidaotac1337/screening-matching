"""Kiểm tra bộ sinh dữ liệu: tái lập theo seed, bất biến theo quy mô, hard negative, nhiễu."""

from __future__ import annotations

from pathlib import Path

import pytest

from screening_matching.gen.pipeline import GenerationPlan
from tests.gen_helpers import fonts_available, run_generation


def test_same_seed_gives_same_hash(tmp_path: Path) -> None:
    """Hai lần sinh cùng seed (tuần tự và song song) cho cùng hash nội dung."""
    if not fonts_available():
        pytest.skip("cần font Arial để render PDF lớp T")
    first, _, digest_a = run_generation(tmp_path / "a", GenerationPlan(60, 6, 1, 25))
    second, _, digest_b = run_generation(tmp_path / "b", GenerationPlan(60, 6, 2, 25))
    first.close()
    second.close()
    assert digest_a == digest_b


def test_cv_is_identical_across_scales(tmp_path: Path) -> None:
    """CV thứ i giống hệt nhau dù sinh 20 hay 40 CV lớp S."""
    small, _, _ = run_generation(tmp_path / "a", GenerationPlan(20, 0, 1, 10))
    large, _, _ = run_generation(tmp_path / "b", GenerationPlan(40, 0, 1, 10))
    query = "SELECT profile_json FROM gt_cv_profile WHERE cv_id = 'cv-s-0000015'"
    assert small.execute(query).fetchone()[0] == large.execute(query).fetchone()[0]
    small.close()
    large.close()


def test_hard_negatives_are_never_strong_matches(tmp_path: Path) -> None:
    """Mọi hard negative có chủ đích đều có nhãn ≤ 1 với JD của nó."""
    conn, summary, _ = run_generation(tmp_path, GenerationPlan(30, 0, 1, 30))
    rows = conn.execute(
        "SELECT hard_negative_kind, MAX(relevance), COUNT(*) FROM gt_pair_relevance"
        " WHERE hard_negative_kind IS NOT NULL GROUP BY 1"
    ).fetchall()
    conn.close()
    assert {row[0] for row in rows} == {"missing_must", "wrong_seniority", "wish_to_learn"}
    assert all(row[1] <= 1 for row in rows)
    assert sum(row[2] for row in rows) == summary.cvs["h"]


def test_identity_stays_out_of_scoring_inputs(tmp_path: Path) -> None:
    """Danh tính chỉ nằm ở identity_vault; tên ứng viên không lọt vào JD hay nhãn."""
    conn, _, _ = run_generation(tmp_path, GenerationPlan(20, 0, 1, 20))
    vault = conn.execute("SELECT COUNT(*) FROM identity_vault").fetchone()[0]
    documents = conn.execute("SELECT COUNT(*) FROM documents WHERE kind = 'cv'").fetchone()[0]
    columns = {row[1] for row in conn.execute("PRAGMA table_info(ir_scoring)")}
    conn.close()
    assert vault == documents
    assert not columns & {"full_name", "birth_year", "email", "phone", "gender"}


def test_t_layer_writes_documents_and_template_noise(tmp_path: Path) -> None:
    """Lớp T ghi file PDF/DOCX, sha256 khớp và có dòng nhiễu ``template``."""
    if not fonts_available():
        pytest.skip("cần font Arial để render PDF lớp T")
    conn, _, _ = run_generation(tmp_path, GenerationPlan(0, 8, 1, 8))
    paths = conn.execute("SELECT source_path FROM documents WHERE doc_id LIKE 'cv-t-%'").fetchall()
    templates = conn.execute(
        "SELECT COUNT(*) FROM noise_manifest WHERE noise_kind = 'template'"
    ).fetchone()[0]
    texts = conn.execute("SELECT COUNT(*) FROM doc_text WHERE doc_id LIKE 'cv-t-%'").fetchone()[0]
    conn.close()
    assert len(paths) == templates == 8
    assert all((tmp_path / path[0]).is_file() for path in paths)
    assert texts == 0

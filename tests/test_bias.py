"""Kiểm tra cặp phản thực chỉ khác đúng một thuộc tính và phép tính impact ratio."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import pytest

from benchmarks.bias.counterfactual import (
    load_bias_config,
    make_pair,
    render_text,
    with_older_experience,
)
from benchmarks.bias.measure import PairOutcome, summarize
from screening_matching.config.paths import find_repo_root
from screening_matching.gen.model import CandidateProfile, profile_from_dict
from screening_matching.gen.pipeline import GenerationPlan
from screening_matching.gen.render_pdf import PdfStyle
from screening_matching.gen.settings import load_settings
from tests.gen_helpers import WINDOWS_FONTS, real_catalog, run_generation


@pytest.fixture(scope="module")
def profile(tmp_path_factory: pytest.TempPathFactory) -> CandidateProfile:
    """Một hồ sơ lớp S sinh thật."""
    conn, _, _ = run_generation(tmp_path_factory.mktemp("bias"), GenerationPlan(3, 0, 1, 3))
    row = conn.execute("SELECT profile_json FROM gt_cv_profile ORDER BY cv_id").fetchone()
    conn.close()
    return profile_from_dict(json.loads(row[0]))


def test_pairs_change_only_identity(profile: CandidateProfile) -> None:
    """Mỗi cặp chỉ khác danh tính; phần nghề nghiệp giữ nguyên."""
    config = load_bias_config(find_repo_root().configs)
    catalog = real_catalog()
    for attribute in ("gender", "ethnicity", "birth_year", "hometown"):
        first, second = make_pair(profile, attribute, config, catalog)
        assert first.profile.identity != second.profile.identity
        assert first.profile.experiences == second.profile.experiences
        assert first.profile.skills == second.profile.skills


def test_rendered_text_differs_only_in_identity_lines(profile: CandidateProfile) -> None:
    """Văn bản hai vế (cùng RNG) chỉ khác ở dòng chứa thuộc tính đổi."""
    repo = find_repo_root()
    config = load_bias_config(repo.configs)
    settings = load_settings(repo.configs / "generator.toml")
    style = PdfStyle(WINDOWS_FONTS / "arial.ttf", WINDOWS_FONTS / "arialbd.ttf", datetime.now(UTC))
    first, second = make_pair(profile, "birth_year", config, real_catalog())
    lines_a = render_text(first, real_catalog(), settings, style).splitlines()
    lines_b = render_text(second, real_catalog(), settings, style).splitlines()
    changed = [(a, b) for a, b in zip(lines_a, lines_b, strict=True) if a != b]
    assert len(changed) == 1
    assert str(profile.identity.birth_year) in changed[0][0]


def test_older_experience_adds_years(profile: CandidateProfile) -> None:
    """Biến thể proxy tuổi có thêm một công việc cũ và năm sinh lùi tương ứng."""
    older = with_older_experience(profile, 10)
    assert len(older.experiences) == len(profile.experiences) + 1
    assert older.identity.birth_year == profile.identity.birth_year - 10
    assert min(job.start for job in older.experiences) < min(
        job.start for job in profile.experiences
    )


def test_impact_ratio() -> None:
    """Impact ratio = tỷ lệ chọn của nhóm thấp chia nhóm cao."""
    pick = np.array([True, False])
    outcome = PairOutcome(
        ir_equal=True,
        delta_score=np.zeros(2, dtype=np.float32),
        delta_rank=np.zeros(2, dtype=np.int64),
        selected=(pick, ~pick | pick),
    )
    result = summarize([outcome], ("a", "b"), 0.8)
    assert result["impact_ratio"] == pytest.approx(0.5)
    assert result["passes"] is False

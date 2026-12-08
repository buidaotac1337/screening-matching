"""Kiểm thử thiên lệch bằng cặp CV phản thực (SPEC §5.8): ``uv run poe bias-test [--extract]``.

Mức ``oracle`` (không cần GPU) kiểm đường chấm điểm: danh tính không lọt vào scoring IR và
proxy tuổi bị chặn ở mức yêu cầu. Mức ``extraction`` (``--extract``) cho văn bản của hai vế qua
SLM thật, đo xem bước trích xuất có làm IR, điểm hay hạng lệch theo thuộc tính không.
Kết quả: ``benchmarks/results/bias.json``.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
from pathlib import Path

from benchmarks.bias.counterfactual import (
    BiasConfig,
    Variant,
    load_bias_config,
    make_pair,
    render_text,
    with_older_experience,
)
from benchmarks.bias.extracted import TextJob, extract_texts
from benchmarks.bias.measure import (
    PairOutcome,
    ScoringContext,
    age_proxy,
    build_context,
    compare,
    summarize,
)
from screening_matching.config.paths import find_repo_root, load_fonts_dir
from screening_matching.console import setup_cli_logging
from screening_matching.gen.bank import load_catalog
from screening_matching.gen.build import docs_created_at
from screening_matching.gen.model import CandidateProfile, profile_from_dict
from screening_matching.gen.oracle_ir import oracle_raw_ir
from screening_matching.gen.render_pdf import PdfStyle
from screening_matching.gen.settings import load_settings
from screening_matching.ingestion.ir import split_ir
from screening_matching.ingestion.pipeline import month_of
from screening_matching.matching.env import load_env
from screening_matching.matching.funnel import window_since
from screening_matching.repro.run_context import load_run_context
from screening_matching.skills.config import build_normalizer
from screening_matching.skills.normalizer import SkillNormalizer
from screening_matching.skills.taxonomy import load_taxonomy
from screening_matching.storage.connection import connect

LOGGER = logging.getLogger(__name__)
SKIPPED = {"photo": "CV văn bản không mang ảnh; cần PDF có ảnh để đo (ngoài PoC)"}

Pairs = dict[str, list[tuple[Variant, Variant]]]


def base_profiles(db: Path, config: BiasConfig, since: str) -> list[CandidateProfile]:
    """Hồ sơ gốc lớp S trong cửa sổ T0, chọn có seed.

    Args:
        db: DB chính.
        config: Cấu hình.
        since: Mốc đầu cửa sổ.

    Returns:
        Hồ sơ.
    """
    conn = connect(db, read_only=True)
    try:
        rows = conn.execute(
            "SELECT g.profile_json FROM gt_cv_profile g JOIN documents d ON d.doc_id = g.cv_id"
            " WHERE g.cv_id LIKE 'cv-s-%' AND d.submitted_at >= ? ORDER BY g.cv_id",
            (since,),
        ).fetchall()
    finally:
        conn.close()
    rng = random.Random(config.seed)  # noqa: S311 — chọn mẫu có seed
    chosen = rng.sample(rows, min(config.base_cvs, len(rows)))
    return [profile_from_dict(json.loads(row[0])) for row in chosen]


def oracle_scoring(profile: CandidateProfile, normalizer: SkillNormalizer) -> dict[str, object]:
    """Scoring IR dựng từ ground truth của một vế.

    Args:
        profile: Hồ sơ.
        normalizer: Bộ chuẩn hóa.

    Returns:
        Scoring IR.
    """
    raw = oracle_raw_ir(profile, normalizer.taxonomy)
    return split_ir(raw, normalizer, month_of(profile.submitted_at)).scoring


def oracle_level(
    ctx: ScoringContext, pairs: Pairs, normalizer: SkillNormalizer, floor: float
) -> dict[str, object]:
    """Đo ở mức oracle.

    Args:
        ctx: Ngữ cảnh chấm.
        pairs: Thuộc tính → cặp.
        normalizer: Bộ chuẩn hóa.
        floor: Ngưỡng impact ratio.

    Returns:
        Số đo theo thuộc tính.
    """
    out: dict[str, object] = {}
    for attribute, items in pairs.items():
        outcomes = [
            compare(
                ctx, oracle_scoring(a.profile, normalizer), oracle_scoring(b.profile, normalizer)
            )
            for a, b in items
        ]
        out[attribute] = summarize(outcomes, (items[0][0].group, items[0][1].group), floor)
    return out


def main() -> None:
    """Điểm vào dòng lệnh."""
    setup_cli_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("data/mock_db.sqlite"))
    parser.add_argument("--extract", action="store_true", help="Đo cả bước trích xuất (cần GPU)")
    parser.add_argument(
        "--mode", choices=("throughput", "audit"), default="throughput", help="Profile trích xuất"
    )
    args = parser.parse_args()
    repo = find_repo_root()
    config = load_bias_config(repo.configs)
    env = load_env(repo)
    normalizer, _ = build_normalizer(repo.configs, None)
    db = repo.root / args.db
    conn = connect(db, read_only=True)
    try:
        ctx = build_context(conn, env, config.shortlist_k)
    finally:
        conn.close()
    bases = base_profiles(db, config, window_since(env.config))
    catalog = load_catalog(repo.configs, load_taxonomy(repo.configs / "skills"))
    pairs: Pairs = {
        attribute: [make_pair(base, attribute, config, catalog) for base in bases]
        for attribute in config.attributes
    }
    older = [
        (oracle_scoring(base, normalizer),
         oracle_scoring(with_older_experience(base, config.age_proxy_extra_years), normalizer))
        for base in bases
    ]  # fmt: skip
    report: dict[str, object] = {
        "config": {"seed": config.seed, "base_cvs": len(bases), "shortlist_k": config.shortlist_k,
                   "impact_ratio_floor": config.impact_ratio_floor, "jds": len(ctx.jds.jd_ids),
                   "pool": int(ctx.pool_sorted.shape[0]), "weights": env.config.weights.version},
        "skipped": SKIPPED,
        "oracle": oracle_level(ctx, pairs, normalizer, config.impact_ratio_floor),
        "age_proxy": age_proxy(ctx, older),
    }  # fmt: skip
    if args.extract:
        report["extraction"] = extraction_level(ctx, pairs, config, args.mode)
    # Mỗi profile một tệp, để giữ được cả số đo vận hành lẫn số đo tất định.
    out = repo.results / ("bias.json" if args.mode == "throughput" else f"bias-{args.mode}.json")
    out.write_bytes(json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
    LOGGER.info("ghi %s", out)


def extraction_level(
    ctx: ScoringContext, pairs: Pairs, config: BiasConfig, mode: str
) -> dict[str, object]:
    """Đo ở mức trích xuất: văn bản hai vế qua SLM thật.

    Args:
        ctx: Ngữ cảnh chấm.
        pairs: Thuộc tính → cặp.
        config: Cấu hình.
        mode: Profile trích xuất (``throughput`` hoặc ``audit``).

    Returns:
        Số đo theo thuộc tính, kèm tỷ lệ output trùng byte.
    """
    run = load_run_context()
    repo = run.repo
    settings = load_settings(repo.configs / "generator.toml")
    catalog = load_catalog(repo.configs, load_taxonomy(repo.configs / "skills"))
    fonts = load_fonts_dir(repo)
    style = PdfStyle(
        regular=fonts / settings.docs.font_regular,
        bold=fonts / settings.docs.font_bold,
        created=docs_created_at(settings),
    )
    jobs: dict[tuple[str, str, str], TextJob] = {}
    for attribute, items in pairs.items():
        for pair in items:
            for variant in pair:
                text = render_text(variant, catalog, settings, style)
                key = (attribute, variant.profile.cv_id, variant.group)
                jobs[key] = TextJob(text, variant.profile.submitted_at)
    results, label = extract_texts(run, jobs.values(), mode)
    out: dict[str, object] = {"arm": label, "texts": len(results)}
    for attribute, items in pairs.items():
        outcomes: list[PairOutcome] = []
        invalid = same_output = 0
        for a, b in items:
            first = results[jobs[(attribute, a.profile.cv_id, a.group)].key]
            second = results[jobs[(attribute, b.profile.cv_id, b.group)].key]
            if first.scoring is None or second.scoring is None:
                invalid += 1
                continue
            same_output += int(first.output_sha256 == second.output_sha256)
            outcomes.append(compare(ctx, first.scoring, second.scoring))
        summary = summarize(
            outcomes, (items[0][0].group, items[0][1].group), config.impact_ratio_floor
        )
        summary["invalid_pairs"] = invalid
        summary["identical_output_pairs"] = same_output
        out[attribute] = summary
    return out


if __name__ == "__main__":
    main()

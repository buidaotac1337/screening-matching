"""Điều phối sinh toàn bộ bộ dữ liệu: JD, hard negative, lớp S, lớp T, nhãn liên quan."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import repeat

import numpy as np

from screening_matching.gen.build import CvRecord, GenContext, Row, build_range, build_requests
from screening_matching.gen.jds import HardNegative, generate_jd, hard_negatives
from screening_matching.gen.model import JobRequirement
from screening_matching.gen.relevance import FeatureBuilder, label_jd
from screening_matching.gen.render_jd import render_jd
from screening_matching.gen.rng import entity_rng
from screening_matching.gen.writer import write_cvs, write_jds, write_relevance

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class GenerationPlan:
    """Quy mô và cách chạy của một lần sinh.

    Attributes:
        s_cvs: Số CV lớp S.
        t_cvs: Số CV lớp T.
        workers: Số tiến trình con (1 là chạy tuần tự trong tiến trình hiện tại).
        chunk: Số CV mỗi khối công việc.
    """

    s_cvs: int
    t_cvs: int
    workers: int
    chunk: int


@dataclass(frozen=True, slots=True)
class GenerationSummary:
    """Số lượng đã sinh.

    Attributes:
        jds: Tổng số JD.
        cvs: Số CV theo lớp (``s``, ``t``, ``h`` cho hard negative).
        relevance_rows: Số dòng nhãn liên quan đã ghi.
    """

    jds: int
    cvs: dict[str, int]
    relevance_rows: int


def generate_dataset(
    ctx: GenContext, plan: GenerationPlan, conn: sqlite3.Connection
) -> GenerationSummary:
    """Sinh và ghi toàn bộ bộ dữ liệu vào cơ sở dữ liệu đã migrate.

    Args:
        ctx: Ngữ cảnh sinh.
        plan: Quy mô.
        conn: Kết nối ghi (tiến trình ghi duy nhất).

    Returns:
        Tóm tắt số lượng.
    """
    settings, catalog = ctx.settings, ctx.catalog
    total_jds = settings.scale.open_jds + settings.scale.closed_jds
    jobs = [generate_jd(settings, catalog, index) for index in range(total_jds)]
    texts = [
        render_jd(entity_rng(settings.seed, "jd-text", i), catalog, j) for i, j in enumerate(jobs)
    ]
    write_jds(conn, list(zip(jobs, texts, strict=True)))
    open_jobs = [job for job in jobs if job.status == "open"]
    builder = FeatureBuilder(
        skill_ids=catalog.taxonomy.ids(),
        family_ids=tuple(catalog.roles),
        locations=tuple(settings.population.location_weights),
    )
    negatives = [item for job in open_jobs for item in hard_negatives(settings, job)]
    counts = {
        "h": _store(conn, ctx, builder, iter([build_requests(ctx, [n.request for n in negatives])]))
    }
    for layer, count in (("s", plan.s_cvs), ("t", plan.t_cvs)):
        LOGGER.info("lớp %s: %d CV", layer, count)
        counts[layer] = _store(conn, ctx, builder, _chunks(ctx, plan, layer, count))
    rows = relevance_rows(builder, open_jobs, negatives)
    write_relevance(conn, rows)
    return GenerationSummary(jds=len(jobs), cvs=counts, relevance_rows=len(rows))


def relevance_rows(
    builder: FeatureBuilder, open_jobs: list[JobRequirement], negatives: list[HardNegative]
) -> list[Row]:
    """Nhãn liên quan cho mọi JD đang mở: các cặp nhãn ≥ 1 và mọi cặp hard negative.

    Cặp không được ghi có nhãn 0.

    Args:
        builder: Bộ dựng đặc trưng đã nạp đủ hồ sơ.
        open_jobs: JD đang mở.
        negatives: Hard negative có chủ đích.

    Returns:
        Các dòng (jd_id, cv_id, nhãn, loại hard negative).
    """
    features = builder.build()
    row_of = {cv_id: row for row, cv_id in enumerate(features.cv_ids)}
    kinds = {(item.jd_id, item.request.cv_id): item.kind for item in negatives}
    rows: list[Row] = []
    for job in open_jobs:
        labels = label_jd(features, job, builder)
        chosen = set(np.flatnonzero(labels >= 1).tolist())
        chosen.update(row_of[cv] for jd, cv in kinds if jd == job.jd_id)
        for row in sorted(chosen):
            cv_id = features.cv_ids[row]
            rows.append((job.jd_id, cv_id, int(labels[row]), kinds.get((job.jd_id, cv_id))))
    return rows


def _chunks(
    ctx: GenContext, plan: GenerationPlan, layer: str, count: int
) -> Iterator[list[CvRecord]]:
    """Sinh các khối CV, song song nếu ``workers > 1``; giữ đúng thứ tự khối."""
    bounds = [(start, min(start + plan.chunk, count)) for start in range(0, count, plan.chunk)]
    if plan.workers <= 1:
        yield from (build_range(ctx, layer, item) for item in bounds)
        return
    with ProcessPoolExecutor(max_workers=plan.workers) as pool:
        yield from pool.map(build_range, repeat(ctx), repeat(layer), bounds)


def _store(
    conn: sqlite3.Connection,
    ctx: GenContext,
    builder: FeatureBuilder,
    chunks: Iterator[list[CvRecord]],
) -> int:
    """Ghi các khối CV và nạp hồ sơ vào bộ dựng đặc trưng."""
    written = 0
    for records in chunks:
        write_cvs(conn, records, ctx.generator_sha256)
        for record in records:
            builder.add(record.profile)
        written += len(records)
        LOGGER.info("  đã ghi %d CV", written)
    return written

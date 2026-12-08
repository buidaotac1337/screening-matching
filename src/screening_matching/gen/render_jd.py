"""Render JD tổng hợp ra text để hiển thị và đưa vào ``doc_text``."""

from __future__ import annotations

import random

from screening_matching.gen.bank import Catalog
from screening_matching.gen.model import JobRequirement


def render_jd(rng: random.Random, catalog: Catalog, job: JobRequirement) -> str:
    """Render một JD thành text.

    Args:
        rng: RNG của JD.
        catalog: Dữ liệu tĩnh.
        job: Yêu cầu JD.

    Returns:
        Text JD, kết thúc bằng xuống dòng.
    """
    bank = catalog.bank
    lang = job.lang
    domain = rng.choice(bank.items(f"domains.{lang}"))
    intro = rng.choice(bank.items(f"sentences.jd_intro_{lang}")).format_map(
        {"t": job.title, "d": domain}
    )

    def label(key: str) -> str:
        return bank.label(f"sections.{lang}.{key}")

    def names(skills: tuple[str, ...]) -> str:
        return ", ".join(catalog.taxonomy.name(skill) for skill in skills)

    yes, no = ("Có", "Không") if lang == "vi" else ("Yes", "No")
    lines = [
        job.title,
        intro,
        f"{label('jd_must')}: {names(job.must_have)}",
        f"{label('jd_nice')}: {names(job.nice_to_have)}",
        f"{label('jd_years')}: {job.min_years}",
        f"{label('jd_location')}: {job.location}",
        f"{label('jd_remote')}: {yes if job.remote_ok else no}",
        f"{label('jd_cap')}: {job.cap}",
    ]
    return "\n".join(lines) + "\n"

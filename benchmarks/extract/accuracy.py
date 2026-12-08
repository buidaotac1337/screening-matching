"""So IR trích xuất với ground truth: P/R/F1 theo trường, tách theo nhóm (SPEC §5.1).

Module đánh giá là nơi duy nhất được đọc bảng ``gt_*`` và ``noise_manifest``.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Final

from screening_matching.typed_mapping import Mapping

# Sai lệch số năm kinh nghiệm tối đa vẫn tính là đúng (±6 tháng).
YEARS_TOLERANCE: Final = 0.5
SET_FIELDS: Final = ("skills", "learning", "degrees")


@dataclass(frozen=True, slots=True)
class Truth:
    """Ground truth của một CV, ở dạng so được với scoring IR.

    Attributes:
        lang: Ngôn ngữ CV.
        template: Template trình bày.
        noise: Các loại nhiễu đã áp.
        skills: Kỹ năng thật.
        learning: Kỹ năng chỉ ở mục "đang tìm hiểu".
        degrees: Bậc học.
        seniority: Cấp bậc.
        years: Tổng số năm kinh nghiệm.
    """

    lang: str
    template: str
    noise: tuple[str, ...]
    skills: frozenset[str]
    learning: frozenset[str]
    degrees: frozenset[str]
    seniority: str
    years: float


def load_truth(conn: sqlite3.Connection, doc_ids: list[str]) -> dict[str, Truth]:
    """Đọc ground truth và nhiễu của các CV.

    Args:
        conn: Kết nối.
        doc_ids: Mã CV.

    Returns:
        ``doc_id`` → ground truth.
    """
    wanted = json.dumps(doc_ids)
    noise: dict[str, list[str]] = defaultdict(list)
    templates: dict[str, str] = {}
    for row in conn.execute(
        "SELECT cv_id, noise_kind, params_json FROM noise_manifest"
        " WHERE cv_id IN (SELECT value FROM json_each(?)) ORDER BY cv_id, noise_kind",
        (wanted,),
    ):
        if row[1] == "template":
            templates[row[0]] = str(json.loads(row[2]).get("name", "?"))
        else:
            noise[row[0]].append(row[1])
    truth: dict[str, Truth] = {}
    for cv_id, profile_json in conn.execute(
        "SELECT cv_id, profile_json FROM gt_cv_profile"
        " WHERE cv_id IN (SELECT value FROM json_each(?))",
        (wanted,),
    ):
        profile = json.loads(profile_json)
        truth[cv_id] = Truth(
            lang=profile["lang"],
            template=templates.get(cv_id, "text"),
            noise=tuple(noise[cv_id]),
            skills=frozenset(profile["skills"]),
            learning=frozenset(profile["wish_to_learn"]),
            degrees=frozenset(item["degree"] for item in profile["education"]),
            seniority=profile["seniority"],
            years=float(profile["total_experience_years"]),
        )
    return truth


@dataclass(slots=True)
class Counts:
    """Bộ đếm cho một nhóm.

    Attributes:
        docs: Số CV.
        tp: True positive theo trường tập hợp.
        fp: False positive.
        fn: False negative.
        exact: Số CV đúng theo trường đơn (cấp bậc, số năm).
    """

    docs: int = 0
    tp: dict[str, int] = field(default_factory=lambda: dict.fromkeys(SET_FIELDS, 0))
    fp: dict[str, int] = field(default_factory=lambda: dict.fromkeys(SET_FIELDS, 0))
    fn: dict[str, int] = field(default_factory=lambda: dict.fromkeys(SET_FIELDS, 0))
    exact: dict[str, int] = field(default_factory=lambda: {"seniority": 0, "years": 0})

    def add(self, predicted: Mapping | None, truth: Truth) -> None:
        """Cộng một CV vào nhóm; IR không hợp lệ tính như trích được rỗng.

        Args:
            predicted: Scoring IR, hoặc ``None``.
            truth: Ground truth.
        """
        self.docs += 1
        ir: Mapping = predicted or {}
        found = {
            "skills": _set(ir.get("skills")),
            "learning": _set(ir.get("learning")),
            "degrees": frozenset(
                str(item.get("degree"))
                for item in _list(ir.get("education"))
                if isinstance(item, dict)
            ),
        }
        expected = {"skills": truth.skills, "learning": truth.learning, "degrees": truth.degrees}
        for name in SET_FIELDS:
            self.tp[name] += len(found[name] & expected[name])
            self.fp[name] += len(found[name] - expected[name])
            self.fn[name] += len(expected[name] - found[name])
        self.exact["seniority"] += int(ir.get("seniority") == truth.seniority)
        years = ir.get("years_total")
        if isinstance(years, int | float):
            self.exact["years"] += int(abs(float(years) - truth.years) <= YEARS_TOLERANCE)

    def summary(self) -> dict[str, object]:
        """P/R/F1 từng trường tập hợp và độ chính xác trường đơn.

        Returns:
            Dict kết quả.
        """
        out: dict[str, object] = {"docs": self.docs}
        for name in SET_FIELDS:
            out[name] = prf(self.tp[name], self.fp[name], self.fn[name])
        for name, hits in self.exact.items():
            out[f"{name}_accuracy"] = round(hits / self.docs, 4) if self.docs else 0.0
        return out


def prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    """Precision, recall, F1.

    Args:
        tp: True positive.
        fp: False positive.
        fn: False negative.

    Returns:
        ``{"p", "r", "f1"}`` làm tròn 4 chữ số.
    """
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"p": round(precision, 4), "r": round(recall, 4), "f1": round(f1, 4)}


def evaluate(predictions: dict[str, Mapping | None], truth: dict[str, Truth]) -> dict[str, object]:
    """Độ chính xác tổng và theo ngôn ngữ, template, loại nhiễu.

    Args:
        predictions: ``doc_id`` → scoring IR (``None`` nếu không hợp lệ).
        truth: Ground truth.

    Returns:
        ``{"overall", "by_lang", "by_template", "by_noise"}``.
    """
    overall = Counts()
    groups: dict[str, dict[str, Counts]] = {
        "by_lang": defaultdict(Counts),
        "by_template": defaultdict(Counts),
        "by_noise": defaultdict(Counts),
    }
    for doc_id, expected in sorted(truth.items()):
        predicted = predictions.get(doc_id)
        overall.add(predicted, expected)
        groups["by_lang"][expected.lang].add(predicted, expected)
        groups["by_template"][expected.template].add(predicted, expected)
        for kind in expected.noise or ("none",):
            groups["by_noise"][kind].add(predicted, expected)
    result: dict[str, object] = {"overall": overall.summary()}
    for name, buckets in groups.items():
        result[name] = {key: counts.summary() for key, counts in sorted(buckets.items())}
    return result


def unmapped_rate(predictions: dict[str, Mapping | None]) -> float:
    """Tỷ lệ chuỗi kỹ năng thô rơi vào bucket unmapped.

    Args:
        predictions: Scoring IR.

    Returns:
        Tỷ lệ trong ``[0, 1]``.
    """
    total = unmapped = 0
    for ir in predictions.values():
        for item in _list((ir or {}).get("skills_raw")):
            if isinstance(item, dict):
                total += 1
                unmapped += int(item.get("id") is None)
    return round(unmapped / total, 4) if total else 0.0


def _set(value: object) -> frozenset[str]:
    """Tập chuỗi từ một list."""
    return frozenset(item for item in _list(value) if isinstance(item, str))


def _list(value: object) -> list[object]:
    """Giá trị nếu là list."""
    return list(value) if isinstance(value, list) else []

"""Kiểm tra bộ chuẩn hóa kỹ năng: luật, alias, embedding có ngưỡng, cache (SPEC §4D)."""

from __future__ import annotations

from dataclasses import dataclass, field

from screening_matching.config.paths import find_repo_root
from screening_matching.skills.normalizer import (
    ALIAS,
    EMBEDDING,
    UNMAPPED,
    SkillNormalizer,
    clean_skill,
)
from screening_matching.skills.taxonomy import load_taxonomy
from screening_matching.text.legacy_encoding import encode_tcvn3

PREFIXES = ("lap trinh", "ky nang", "kinh nghiem", "su dung")


@dataclass
class FakeEmbedder:
    """Embedding giả: "kube" về một hướng, "hoa" về hướng khác, còn lại hướng thứ ba."""

    calls: list[list[str]] = field(default_factory=list)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Vector 2 chiều theo luật cố định."""
        self.calls.append(list(texts))
        return [_vector(text) for text in texts]


def _vector(text: str) -> list[float]:
    """Vector 3 chiều theo luật cố định."""
    if "kube" in text:
        return [1.0, 0.0, 0.0]
    return [0.0, 0.0, 1.0] if "hoa" in text else [0.0, 1.0, 0.0]


def _normalizer(embedder: FakeEmbedder | None = None) -> SkillNormalizer:
    """Bộ chuẩn hóa trên taxonomy thật."""
    taxonomy = load_taxonomy(find_repo_root().configs / "skills")
    return SkillNormalizer(taxonomy, PREFIXES, 0.82, embedder)


def test_rule_cleaning_strips_prefix_and_punctuation() -> None:
    """Bỏ tiền tố chung, dấu câu hai đầu và đưa về chữ thường."""
    assert clean_skill("- Lập trình Java;", PREFIXES) == "java"
    assert clean_skill("  Kỹ năng   ReactJS ", PREFIXES) == "reactjs"


def test_alias_variants_map_to_canonical_ids() -> None:
    """Ngoặc, số phiên bản, hậu tố js, mất dấu và TCVN3 đều về đúng mã."""
    normalizer = _normalizer()
    tcvn3 = encode_tcvn3("Kiểm thử thủ công")
    raws = ["Java 17", "React.js", "Spring Boot (Java)", "PostgreSQL 15", tcvn3]
    results = normalizer.normalize_many(raws)
    assert [item.method for item in results] == [ALIAS] * len(raws)
    assert [item.canonical_id for item in results][:4] == [
        "java",
        "react",
        "spring_boot",
        "postgresql",
    ]
    assert results[4].canonical_id is not None


def test_embedding_step_respects_threshold_and_cache() -> None:
    """Chuỗi lạ gần một skill thì nhận; xa thì unmapped; gọi lại không embed lần nữa."""
    embedder = FakeEmbedder()
    normalizer = _normalizer(embedder)
    first = normalizer.normalize_many(["kube orchestration xyz", "nghệ thuật cắm hoa"])
    assert first[0].method == EMBEDDING
    assert first[0].canonical_id == "kubernetes"
    assert first[1].method == UNMAPPED
    assert first[1].canonical_id is None
    calls = len(embedder.calls)
    normalizer.normalize_many(["kube orchestration xyz"])
    assert len(embedder.calls) == calls


def test_without_embedder_unknown_goes_to_unmapped() -> None:
    """Tắt bước embedding thì chuỗi không có alias vào bucket unmapped (vẫn giữ raw)."""
    result = _normalizer().normalize_many(["kỹ năng bí ẩn"])[0]
    assert (result.method, result.raw) == (UNMAPPED, "kỹ năng bí ẩn")

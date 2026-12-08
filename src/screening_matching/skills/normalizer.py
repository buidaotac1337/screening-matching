"""Chuẩn hóa chuỗi kỹ năng thô về ``canonical_id`` một cách tất định (SPEC §4D).

Thứ tự: làm sạch bằng luật → tra alias (nhiều biến thể) → láng giềng gần nhất bằng embedding có
ngưỡng → bucket ``unmapped`` (giữ lại và đếm, không bỏ). Kết quả có cache theo chuỗi thô.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final, Protocol

import numpy as np
import numpy.typing as npt

from screening_matching.skills.taxonomy import SkillTaxonomy
from screening_matching.text.legacy_encoding import decode_tcvn3, looks_like_tcvn3
from screening_matching.text.vietnamese import strip_diacritics, to_nfc

ALIAS: Final = "alias"
EMBEDDING: Final = "embedding"
UNMAPPED: Final = "unmapped"
# Không bỏ ngoặc ở hai đầu ("Spring Boot (Java)" cần ngoặc để tách biến thể), và không bỏ dấu
# chấm ở đầu (".NET").
_LEADING_PUNCT: Final = " \t-–•*·,;:[]{}\"'"
_TRAILING_PUNCT: Final = _LEADING_PUNCT + "."
_PARENS: Final = re.compile(r"\(([^)]*)\)?")
_VERSION_SUFFIX: Final = re.compile(r"\s*v?\d+(\.\d+)*\+?$")
_SPACES: Final = re.compile(r"\s+")

type Matrix = npt.NDArray[np.float32]


class Embedder(Protocol):
    """Bất kỳ thứ gì biến chuỗi thành vector (server bge-m3, hoặc bản giả trong test)."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Vector của từng chuỗi, cùng thứ tự."""
        ...


@dataclass(frozen=True, slots=True)
class NormalizedSkill:
    """Kết quả chuẩn hóa một chuỗi kỹ năng.

    Attributes:
        raw: Chuỗi gốc từ IR.
        canonical_id: Mã chuẩn, hoặc ``None`` nếu vào bucket unmapped.
        method: ``alias``, ``embedding`` hoặc ``unmapped``.
        score: Cosine với láng giềng gần nhất (``1.0`` khi khớp alias).
    """

    raw: str
    canonical_id: str | None
    method: str
    score: float


@dataclass(slots=True)
class SkillNormalizer:
    """Bộ chuẩn hóa có cache.

    Attributes:
        taxonomy: Danh mục kỹ năng.
        prefixes: Tiền tố chung (đã bỏ dấu, chữ thường) bị bỏ khi làm sạch.
        threshold: Cosine tối thiểu cho bước embedding.
        embedder: Bộ tạo embedding; ``None`` để bỏ bước embedding.
    """

    taxonomy: SkillTaxonomy
    prefixes: tuple[str, ...]
    threshold: float
    embedder: Embedder | None = None
    _plain_aliases: dict[str, str] = field(init=False)
    _cache: dict[str, NormalizedSkill] = field(init=False, default_factory=dict)
    _index_ids: list[str] = field(init=False, default_factory=list)
    _index: Matrix | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        """Lập bảng alias không dấu để khớp CV bị mất dấu."""
        self._plain_aliases = {strip_diacritics(k): v for k, v in self.taxonomy.aliases.items()}

    def normalize_many(self, raws: list[str]) -> list[NormalizedSkill]:
        """Chuẩn hóa nhiều chuỗi; các chuỗi cần embedding được gửi chung một lô.

        Args:
            raws: Chuỗi kỹ năng thô.

        Returns:
            Kết quả theo đúng thứ tự đầu vào.
        """
        pending = [raw for raw in dict.fromkeys(raws) if raw not in self._cache]
        unresolved: list[tuple[str, str]] = []
        for raw in pending:
            cleaned = clean_skill(raw, self.prefixes)
            found = self._lookup(cleaned)
            if found is not None:
                self._cache[raw] = NormalizedSkill(raw, found, ALIAS, 1.0)
            elif cleaned:
                unresolved.append((raw, cleaned))
            else:
                self._cache[raw] = NormalizedSkill(raw, None, UNMAPPED, 0.0)
        self._resolve_by_embedding(unresolved)
        return [self._cache[raw] for raw in raws]

    def _lookup(self, cleaned: str) -> str | None:
        """Tra alias với các biến thể của chuỗi đã làm sạch."""
        for candidate in lookup_variants(cleaned):
            found = self.taxonomy.aliases.get(candidate) or self._plain_aliases.get(candidate)
            if found is not None:
                return found
        return None

    def _resolve_by_embedding(self, items: list[tuple[str, str]]) -> None:
        """Láng giềng gần nhất trên mọi cách viết đã biết; dưới ngưỡng thì unmapped."""
        if not items:
            return
        if self.embedder is None:
            for raw, _ in items:
                self._cache[raw] = NormalizedSkill(raw, None, UNMAPPED, 0.0)
            return
        index = self._ensure_index(self.embedder)
        queries = _unit_rows(self.embedder.embed([cleaned for _, cleaned in items]))
        scores = queries @ index.T
        for row, (raw, _) in enumerate(items):
            best = int(np.argmax(scores[row]))
            score = float(scores[row, best])
            if score >= self.threshold:
                self._cache[raw] = NormalizedSkill(raw, self._index_ids[best], EMBEDDING, score)
            else:
                self._cache[raw] = NormalizedSkill(raw, None, UNMAPPED, score)

    def _ensure_index(self, embedder: Embedder) -> Matrix:
        """Embedding của mọi cách viết trong bảng alias (tính một lần)."""
        if self._index is None:
            forms = [
                (form, sid) for sid, items in self.taxonomy.surface_forms.items() for form in items
            ]
            self._index_ids = [sid for _, sid in forms]
            self._index = _unit_rows(embedder.embed([form.casefold() for form, _ in forms]))
        return self._index


def clean_skill(raw: str, prefixes: tuple[str, ...]) -> str:
    """Làm sạch bằng luật: NFC, sửa TCVN3, chữ thường, bỏ ký tự thừa ở hai đầu và tiền tố chung.

    Args:
        raw: Chuỗi thô.
        prefixes: Tiền tố (không dấu, chữ thường) cần bỏ.

    Returns:
        Chuỗi đã làm sạch (có thể rỗng).
    """
    text = to_nfc(raw)
    if looks_like_tcvn3(text):
        text = decode_tcvn3(text)
    text = _SPACES.sub(" ", text).lstrip(_LEADING_PUNCT).rstrip(_TRAILING_PUNCT).casefold()
    plain = strip_diacritics(text)
    for prefix in prefixes:
        if plain.startswith(f"{prefix} "):
            text = text[len(prefix) + 1 :].lstrip(_LEADING_PUNCT)
            break
    return text


def lookup_variants(cleaned: str) -> list[str]:
    """Các biến thể để tra alias: nguyên chuỗi, bỏ/lấy phần trong ngoặc, bỏ số phiên bản, bỏ ``js``.

    Args:
        cleaned: Chuỗi đã làm sạch.

    Returns:
        Các biến thể, không trùng, theo thứ tự ưu tiên.
    """
    outside = _PARENS.sub(" ", cleaned)
    inside = [match.strip() for match in _PARENS.findall(cleaned)]
    bases = [cleaned, _SPACES.sub(" ", outside).strip(), *inside]
    variants: list[str] = []
    for base in bases:
        unversioned = _VERSION_SUFFIX.sub("", base).strip()
        for item in (base, unversioned, strip_diacritics(base)):
            variants.append(item)
            variants.extend(
                item[: -len(suffix)].strip()
                for suffix in (".js", "js", " js")
                if item.endswith(suffix) and len(item) > len(suffix)
            )
    return [item for item in dict.fromkeys(variants) if item]


def _unit_rows(vectors: list[list[float]]) -> Matrix:
    """Chuẩn hóa từng hàng về độ dài 1 để tích vô hướng là cosine."""
    matrix = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return (matrix / np.maximum(norms, np.float32(1e-12))).astype(np.float32)

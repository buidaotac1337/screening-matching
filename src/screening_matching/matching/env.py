"""Tài nguyên dùng chung của matching: cấu hình, taxonomy, bảng ký hiệu FTS."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from screening_matching.config.paths import RepoPaths
from screening_matching.matching.config import MatchingConfig, load_matching_config
from screening_matching.matching.features import Vocabulary
from screening_matching.matching.fts import FtsIndexer, SectionSplitter
from screening_matching.repro.hashing import sha256_file
from screening_matching.skills.taxonomy import SkillTaxonomy, load_taxonomy
from screening_matching.text.symbol_tokens import SymbolTokens, load_symbol_tokens

SYMBOLS_FILE = "symbol_tokens.csv"


@dataclass(frozen=True, slots=True)
class MatchEnv:
    """Những thứ phễu cần ngoài DB.

    Attributes:
        config: Cấu hình matching.
        taxonomy: Danh mục kỹ năng.
        symbols: Bảng đổi ký hiệu FTS.
        symbols_sha256: sha256 bảng ký hiệu (thành phần key của chỉ mục).
        source_root: Thư mục mã nguồn ``matching/`` (để băm phiên bản bộ chấm).
    """

    config: MatchingConfig
    taxonomy: SkillTaxonomy
    symbols: SymbolTokens
    symbols_sha256: str
    source_root: Path

    def vocabulary(self) -> Vocabulary:
        """Từ vựng mới (kỹ năng cố định theo taxonomy, địa điểm thêm dần).

        Returns:
            Từ vựng.
        """
        skills = {sid: col for col, sid in enumerate(self.taxonomy.ids())}
        return Vocabulary(skills=skills, locations={}, aliases=self.config.locations)

    def indexer(self) -> FtsIndexer:
        """Bộ ghi chỉ mục FTS.

        Returns:
            Bộ ghi.
        """
        return FtsIndexer(SectionSplitter(self.config.fts), self.symbols, self.symbols_sha256)


def load_env(repo: RepoPaths) -> MatchEnv:
    """Đọc mọi cấu hình matching từ repo.

    Args:
        repo: Đường dẫn repo.

    Returns:
        Tài nguyên matching.
    """
    skills_dir = repo.configs / "skills"
    return MatchEnv(
        config=load_matching_config(repo.configs),
        taxonomy=load_taxonomy(skills_dir),
        symbols=load_symbol_tokens(skills_dir / SYMBOLS_FILE),
        symbols_sha256=sha256_file(skills_dir / SYMBOLS_FILE),
        source_root=Path(__file__).parent,
    )

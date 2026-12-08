"""T0 + T1: chỉ mục FTS5 xếp theo thời điểm nộp và truy vấn BM25 (SPEC §2.1, §4E, B7).

Chỉ index phần kỹ năng/kinh nghiệm đã tách sơ bộ: bỏ khối đầu CV (họ tên, liên hệ) và các mục
học vấn, ngoại ngữ, thông tin cá nhân. Text đi qua ``symbol_tokens`` ở cả lúc index lẫn lúc dựng
truy vấn.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Final

from screening_matching.matching.config import FtsConfig
from screening_matching.repro.hashing import combine_keys, sha256_json
from screening_matching.skills.taxonomy import SkillTaxonomy
from screening_matching.text.symbol_tokens import SymbolTokens
from screening_matching.text.vietnamese import strip_diacritics

_WORD: Final = re.compile(r"\w+")


@dataclass(frozen=True, slots=True)
class SectionSplitter:
    """Nhận diện tiêu đề mục và bỏ các mục không index.

    Attributes:
        config: Cấu hình tách mục.
    """

    config: FtsConfig

    def heading_kind(self, line: str) -> str | None:
        """Từ khóa tiêu đề khớp với dòng, hoặc ``None`` nếu dòng không phải tiêu đề.

        Args:
            line: Một dòng text.

        Returns:
            Từ khóa khớp đầu tiên.
        """
        words = _WORD.findall(strip_diacritics(line).casefold())
        if not words or len(words) > self.config.heading_max_words:
            return None
        joined = " ".join(words)
        return next((word for word in self.config.heading_words if word in joined), None)

    def searchable(self, text: str) -> str:
        """Phần text được index.

        Args:
            text: Text CV đã parse.

        Returns:
            Các dòng thuộc mục được giữ, nối bằng xuống dòng.
        """
        kept: list[str] = []
        keep = False  # khối đầu CV trước tiêu đề đầu tiên là danh tính, không index
        for line in text.splitlines():
            kind = self.heading_kind(line)
            if kind is not None:
                keep = kind not in self.config.skip_sections
                continue
            if keep and line.strip():
                kept.append(line.strip())
        return "\n".join(kept)


def index_key(text_key: str, symbols_sha256: str, config: FtsConfig) -> str:
    """Key của một dòng chỉ mục: đổi text, bảng ký hiệu hay cách tách mục thì index lại.

    Args:
        text_key: Key bước parse.
        symbols_sha256: sha256 ``symbol_tokens.csv``.
        config: Cấu hình tách mục.

    Returns:
        Chuỗi hex 64 ký tự.
    """
    return combine_keys(text_key, symbols_sha256, sha256_json(list(config.skip_sections)))


@dataclass(frozen=True, slots=True)
class FtsIndexer:
    """Ghi chỉ mục FTS theo thứ tự thời điểm nộp.

    Attributes:
        splitter: Bộ tách mục.
        symbols: Bảng đổi ký hiệu.
        symbols_sha256: sha256 bảng ký hiệu.
    """

    splitter: SectionSplitter
    symbols: SymbolTokens
    symbols_sha256: str

    def rebuild(self, conn: sqlite3.Connection) -> int:
        """Xóa và dựng lại chỉ mục cho mọi CV có text, rowid tăng theo ``submitted_at``.

        Args:
            conn: Kết nối ghi.

        Returns:
            Số CV đã index.
        """
        rows = conn.execute(
            "SELECT d.doc_id, d.submitted_at, t.text, t.text_key FROM documents d"
            " JOIN doc_text t USING (doc_id) WHERE d.kind = 'cv' ORDER BY d.submitted_at, d.doc_id"
        ).fetchall()
        with conn:
            conn.execute("DELETE FROM doc_fts")
            conn.execute("DELETE FROM fts_order")
            for rowid, row in enumerate(rows, start=1):
                self._insert(conn, rowid, row)
        return len(rows)

    def add(self, conn: sqlite3.Connection, doc_id: str) -> None:
        """Index (lại) một CV mới; CV mới luôn nhận rowid lớn nhất.

        Args:
            conn: Kết nối ghi (người gọi commit).
            doc_id: Mã CV.
        """
        row = conn.execute(
            "SELECT d.doc_id, d.submitted_at, t.text, t.text_key FROM documents d"
            " JOIN doc_text t USING (doc_id) WHERE d.doc_id = ?",
            (doc_id,),
        ).fetchone()
        old = conn.execute("SELECT fts_rowid FROM fts_order WHERE doc_id = ?", (doc_id,)).fetchone()
        if old is not None:
            conn.execute("DELETE FROM doc_fts WHERE rowid = ?", (old[0],))
            conn.execute("DELETE FROM fts_order WHERE fts_rowid = ?", (old[0],))
        top = conn.execute("SELECT COALESCE(MAX(fts_rowid), 0) FROM fts_order").fetchone()[0]
        self._insert(conn, int(top) + 1, row)

    def _insert(self, conn: sqlite3.Connection, rowid: int, row: sqlite3.Row) -> None:
        """Ghi một dòng chỉ mục và thứ tự của nó."""
        doc_id, submitted_at, text, key = row[0], row[1], row[2], row[3]
        body = self.symbols.apply(self.splitter.searchable(text))
        conn.execute(
            "INSERT INTO doc_fts (rowid, doc_id, search_text) VALUES (?,?,?)",
            (rowid, doc_id, body),
        )
        conn.execute(
            "INSERT INTO fts_order (fts_rowid, doc_id, submitted_at, index_key) VALUES (?,?,?,?)",
            (
                rowid,
                doc_id,
                submitted_at,
                index_key(key, self.symbols_sha256, self.splitter.config),
            ),
        )


def build_query(skill_ids: list[str], taxonomy: SkillTaxonomy, symbols: SymbolTokens) -> str:
    """Truy vấn FTS5: OR mọi cách viết đã biết của các kỹ năng (mở rộng bằng alias).

    Args:
        skill_ids: Mã chuẩn của must-have và nice-to-have.
        taxonomy: Danh mục kỹ năng.
        symbols: Bảng đổi ký hiệu (cùng bảng với lúc index).

    Returns:
        Biểu thức MATCH, rỗng nếu không có kỹ năng.
    """
    phrases: dict[str, None] = {}
    for skill_id in skill_ids:
        for form in taxonomy.surface_forms.get(skill_id, ()):
            words = _WORD.findall(symbols.apply(form).casefold())
            if words:
                phrases['"' + " ".join(words) + '"'] = None
    return " OR ".join(phrases)


def window_start_rowid(conn: sqlite3.Connection, since_iso: str | None) -> int:
    """Rowid nhỏ nhất của cửa sổ T0.

    Args:
        conn: Kết nối.
        since_iso: Mốc đầu cửa sổ, hoặc ``None`` để lấy cả kho (``include_archive``).

    Returns:
        Rowid đầu tiên thuộc cửa sổ (``0`` khi lấy cả kho).
    """
    if since_iso is None:
        return 0
    row = conn.execute(
        "SELECT MIN(fts_rowid) FROM fts_order WHERE submitted_at >= ?", (since_iso,)
    ).fetchone()
    return int(row[0]) if row[0] is not None else 1 << 62


def t1_search(conn: sqlite3.Connection, query: str, min_rowid: int, k: int) -> list[str]:
    """Top-K CV theo BM25 trong cửa sổ T0.

    Args:
        conn: Kết nối.
        query: Biểu thức MATCH.
        min_rowid: Rowid đầu cửa sổ T0.
        k: Số kết quả.

    Returns:
        Mã CV theo hạng BM25 (tốt nhất trước).
    """
    if not query:
        return []
    rows = conn.execute(
        "SELECT doc_id FROM doc_fts WHERE doc_fts MATCH ? AND rowid >= ? ORDER BY rank LIMIT ?",
        (query, min_rowid, k),
    )
    return [row[0] for row in rows]

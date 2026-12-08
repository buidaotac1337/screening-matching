-- Văn bản gốc, text sau parse, chỉ mục FTS, kết quả trích xuất và IR (SPEC §4B).

CREATE TABLE documents (
    doc_id        TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('cv', 'jd')),
    source_path   TEXT NOT NULL,
    mime          TEXT NOT NULL,
    submitted_at  TEXT NOT NULL,  -- ISO-8601 UTC; T0 lọc theo cửa sổ thời gian
    lang_hint     TEXT,
    content_hash  TEXT NOT NULL   -- sha256 của file gốc
) STRICT;

CREATE INDEX documents_kind_submitted ON documents (kind, submitted_at);

CREATE TABLE doc_text (
    doc_id          TEXT PRIMARY KEY REFERENCES documents (doc_id) ON DELETE CASCADE,
    text            TEXT NOT NULL,
    parser_version  TEXT NOT NULL,
    text_key        TEXT NOT NULL
) STRICT;

-- T1: chỉ index phần kỹ năng/kinh nghiệm đã tách sơ bộ, không index cả CV (điểm nghẽn B7).
-- remove_diacritics 2 để CV mất dấu vẫn khớp truy vấn có dấu.
CREATE VIRTUAL TABLE doc_fts USING fts5 (
    doc_id UNINDEXED,
    search_text,
    tokenize = 'unicode61 remove_diacritics 2'
);

-- Append-only: mỗi lần trích xuất lại tạo run_id mới, không sửa bản ghi cũ.
CREATE TABLE extraction_runs (
    run_id         TEXT NOT NULL,
    doc_id         TEXT NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    extract_key    TEXT NOT NULL,
    manifest_hash  TEXT NOT NULL,
    raw_output     TEXT NOT NULL,
    finish_reason  TEXT NOT NULL,
    valid          INTEGER NOT NULL CHECK (valid IN (0, 1)),
    errors_json    TEXT NOT NULL DEFAULT '[]',
    tokens_in      INTEGER NOT NULL,
    tokens_cached  INTEGER NOT NULL,
    tokens_out     INTEGER NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (run_id, doc_id)
) STRICT;

CREATE INDEX extraction_runs_key ON extraction_runs (extract_key);

CREATE TRIGGER extraction_runs_append_only
BEFORE UPDATE ON extraction_runs
BEGIN
    SELECT RAISE(ABORT, 'extraction_runs là append-only');
END;

-- Scoring view: KHÔNG chứa trường danh tính (SPEC §4K).
CREATE TABLE ir_scoring (
    doc_id          TEXT PRIMARY KEY REFERENCES documents (doc_id) ON DELETE CASCADE,
    norm_key        TEXT NOT NULL,
    ir_json         TEXT NOT NULL,
    current_run_id  TEXT NOT NULL
) STRICT;

-- Chỉ để hiển thị cho recruiter; module chấm điểm không được đọc bảng này.
CREATE TABLE identity_vault (
    doc_id      TEXT PRIMARY KEY REFERENCES documents (doc_id) ON DELETE CASCADE,
    full_name   TEXT,
    birth_year  INTEGER,
    grad_years  TEXT,  -- mảng JSON
    gender      TEXT,
    phone       TEXT,
    email       TEXT,
    address     TEXT,
    photo_ref   TEXT,
    extra_json  TEXT NOT NULL DEFAULT '{}'
) STRICT;

CREATE TABLE jd_requirements (
    jd_id     TEXT PRIMARY KEY REFERENCES documents (doc_id) ON DELETE CASCADE,
    req_json  TEXT NOT NULL,
    cap       INTEGER NOT NULL CHECK (cap > 0),
    status    TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    jd_key    TEXT NOT NULL
) STRICT;

CREATE INDEX jd_requirements_status ON jd_requirements (status);

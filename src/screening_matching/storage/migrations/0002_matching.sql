-- Cache matching, phân bổ, trạng thái invalidation, quyết định recruiter và audit (SPEC §4B, §4F).

-- Top-K mỗi JD. Khóa chính sắp theo điểm giảm dần để đọc Top-K là quét chỉ mục, không cần sort.
CREATE TABLE match_topk (
    jd_id            TEXT NOT NULL REFERENCES jd_requirements (jd_id) ON DELETE CASCADE,
    cv_id            TEXT NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    score            REAL NOT NULL,
    components_json  TEXT NOT NULL,  -- điểm thành phần + evidence
    match_key        TEXT NOT NULL,
    computed_at      TEXT NOT NULL,
    PRIMARY KEY (jd_id, score DESC, cv_id)
) STRICT, WITHOUT ROWID;

-- Mỗi cặp (CV, JD) chỉ có một dòng; đồng thời phục vụ chiều N–1.
CREATE UNIQUE INDEX match_topk_cv_jd ON match_topk (cv_id, jd_id);

CREATE TABLE assignments (
    batch_id    TEXT NOT NULL,
    cv_id       TEXT NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    jd_id       TEXT NOT NULL REFERENCES jd_requirements (jd_id) ON DELETE CASCADE,
    score       REAL NOT NULL,
    solver      TEXT NOT NULL,
    objective   REAL NOT NULL,
    gap         REAL,  -- NULL với solver chính xác
    created_at  TEXT NOT NULL,
    PRIMARY KEY (batch_id, cv_id, jd_id)
) STRICT;

-- Cache key theo từng bước để biết dòng nào cần tính lại.
CREATE TABLE stage_state (
    doc_id  TEXT NOT NULL REFERENCES documents (doc_id) ON DELETE CASCADE,
    stage   TEXT NOT NULL CHECK (stage IN ('text', 'extract', 'norm', 'match')),
    key     TEXT NOT NULL,
    dirty   INTEGER NOT NULL DEFAULT 0 CHECK (dirty IN (0, 1)),
    PRIMARY KEY (doc_id, stage)
) STRICT;

CREATE INDEX stage_state_dirty ON stage_state (stage) WHERE dirty = 1;

-- Ghi đè bắt buộc có lý do; không có quyết định auto-reject.
CREATE TABLE review_decisions (
    id               INTEGER PRIMARY KEY,
    item_id          TEXT NOT NULL,
    reviewer         TEXT NOT NULL,
    decision         TEXT NOT NULL CHECK (decision IN ('approve', 'override', 'defer')),
    override_reason  TEXT,
    ts               TEXT NOT NULL,
    CHECK (decision <> 'override' OR override_reason IS NOT NULL)
) STRICT;

CREATE INDEX review_decisions_item ON review_decisions (item_id);

-- Append-only, không chứa PII; mọi lần mở danh tính đều ghi vào đây.
CREATE TABLE audit_log (
    id             INTEGER PRIMARY KEY,
    ts             TEXT NOT NULL,
    actor          TEXT NOT NULL,
    action         TEXT NOT NULL,
    object_ref     TEXT NOT NULL,
    manifest_hash  TEXT
) STRICT;

CREATE TRIGGER audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log là append-only');
END;

CREATE TRIGGER audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log là append-only');
END;

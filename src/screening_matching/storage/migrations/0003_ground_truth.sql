-- Ground truth của dữ liệu tổng hợp (SPEC §4A).
-- Pipeline KHÔNG được đọc các bảng này; chỉ module đánh giá được đọc.

CREATE TABLE gt_cv_profile (
    cv_id             TEXT PRIMARY KEY,
    profile_json      TEXT NOT NULL,
    generator_sha256  TEXT NOT NULL
) STRICT;

CREATE TABLE gt_jd_requirements (
    jd_id              TEXT PRIMARY KEY,
    requirements_json  TEXT NOT NULL
) STRICT;

CREATE TABLE gt_pair_relevance (
    jd_id               TEXT NOT NULL,
    cv_id               TEXT NOT NULL,
    relevance           INTEGER NOT NULL CHECK (relevance BETWEEN 0 AND 3),
    hard_negative_kind  TEXT,  -- NULL nếu không phải hard negative
    PRIMARY KEY (jd_id, cv_id)
) STRICT, WITHOUT ROWID;

CREATE TABLE noise_manifest (
    cv_id        TEXT NOT NULL,
    noise_kind   TEXT NOT NULL,
    params_json  TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (cv_id, noise_kind)
) STRICT;

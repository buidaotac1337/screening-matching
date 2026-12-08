-- Trạng thái BPMN simulator, file riêng bpmn_state.sqlite để không tranh khóa ghi với DB chính (B6).
-- Biến process chỉ chứa tham chiếu (doc_id, jd_id, batch_id), không chứa nội dung CV.

CREATE TABLE process_instances (
    id              TEXT PRIMARY KEY,
    process_key     TEXT NOT NULL,
    business_key    TEXT,
    status          TEXT NOT NULL CHECK (status IN ('active', 'completed', 'incident')),
    current_node    TEXT,
    variables_json  TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    ended_at        TEXT
) STRICT;

-- Một business key chỉ có một instance đang chạy (idempotent khi cùng CV đến hai lần).
CREATE UNIQUE INDEX process_instances_active_key
    ON process_instances (process_key, business_key)
    WHERE status <> 'completed' AND business_key IS NOT NULL;

CREATE TABLE jobs (
    id               TEXT PRIMARY KEY,
    instance_id      TEXT NOT NULL REFERENCES process_instances (id),
    node_id          TEXT NOT NULL,
    topic            TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('pending', 'locked', 'done', 'dead', 'error')),
    retries          INTEGER NOT NULL,
    due_at           TEXT NOT NULL,
    lock_owner       TEXT,
    lock_expires_at  TEXT,
    error_message    TEXT,
    idempotency_key  TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
) STRICT;

CREATE INDEX jobs_acquire ON jobs (topic, status, due_at);

CREATE TABLE user_tasks (
    id            TEXT PRIMARY KEY,
    instance_id   TEXT NOT NULL REFERENCES process_instances (id),
    node_id       TEXT NOT NULL,
    name          TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('open', 'completed')),
    created_at    TEXT NOT NULL,
    completed_at  TEXT,
    outcome_json  TEXT
) STRICT;

CREATE INDEX user_tasks_open ON user_tasks (status, node_id);

CREATE TABLE timers (
    process_key   TEXT PRIMARY KEY,
    next_fire_at  TEXT NOT NULL
) STRICT;

-- Nhật ký sự kiện cho SSE và bộ đếm theo node; append-only.
CREATE TABLE events (
    id            INTEGER PRIMARY KEY,
    ts            TEXT NOT NULL,
    kind          TEXT NOT NULL,
    process_key   TEXT,
    instance_id   TEXT,
    node_id       TEXT,
    payload_json  TEXT NOT NULL
) STRICT;

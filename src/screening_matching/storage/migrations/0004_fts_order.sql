-- rowid của doc_fts xếp theo thời điểm nộp (SPEC §4E, điểm nghẽn B7).
-- T0 khi đó là ràng buộc "rowid >= ?" mà FTS5 áp ngay khi duyệt doclist, tức là lọc trước MATCH
-- thay vì lọc sau khi đã chấm BM25 cho cả kho. CV mới đến sau luôn nhận rowid lớn hơn.

CREATE TABLE fts_order (
    fts_rowid     INTEGER PRIMARY KEY,
    doc_id        TEXT NOT NULL UNIQUE REFERENCES documents (doc_id) ON DELETE CASCADE,
    submitted_at  TEXT NOT NULL,
    index_key     TEXT NOT NULL  -- H(text_key, symbol_tokens, cấu hình tách mục)
) STRICT;

CREATE INDEX fts_order_submitted ON fts_order (submitted_at, fts_rowid);

-- Hàng đợi trích xuất lazy (SPEC §2.3): CV chưa có IR lọt T1 của một JD. Khử trùng theo doc_id,
-- nên nhiều JD cùng cần một CV chỉ tạo một việc. Ưu tiên nhỏ hơn chạy trước.
CREATE TABLE lazy_queue (
    doc_id        TEXT PRIMARY KEY REFERENCES documents (doc_id) ON DELETE CASCADE,
    priority      INTEGER NOT NULL,
    requested_by  TEXT NOT NULL,  -- JD đầu tiên yêu cầu
    enqueued_at   TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'failed'))
) STRICT;

CREATE INDEX lazy_queue_pending ON lazy_queue (status, priority);

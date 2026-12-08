# Đặc tả PoC: CV–JD Screening & Matching

Bản đặc tả (spec) thực tế để giao thẳng cho AI agent dựng khung PoC, chạy mô phỏng tải và tự xuất bản thiết kế nháp.

---

## 1. Mục tiêu & Phạm vi PoC

Xây dựng một hệ thống độc lập mô phỏng luồng CV–JD Screening, tách bạch 3 tầng:

1. **Offline Batch / Ingestion:** `SLM + GBNF + KV-Cache` trích xuất văn bản thô sang biểu diễn có cấu trúc (IR).
2. **Matching Engine:** Thuật toán Heuristic (1–N, N–1) và Metaheuristic (M–N) chạy hoàn toàn trên dữ liệu số hóa, kết hợp Software Cache.
3. **Online Search / Responsiveness Layer:** API truy vấn đọc từ cache để đo độ phản hồi thực tế khi có nhiều bản ghi.

---

## 2. Cấu trúc thư mục giao cho Agent

```text
cv-screening-poc/
├── configs/
│   ├── manifest.json          # Pin cứng version model, GBNF, prompt, seed
│   └── schema.gbnf            # Grammar ép đầu ra tối giản
├── data/
│   └── mock_db.sqlite         # DB mô phỏng (CVs, JDs, Extracted_IR, Match_Cache)
├── src/
│   ├── gen_synthetic_db.py    # Sinh dữ liệu giả lập có kiểm soát
│   ├── extractor.py           # Gọi SLM (llama.cpp / vLLM) + GBNF + KV-Cache
│   ├── matcher.py             # Heuristic scoring & Metaheuristic assignment
│   └── search_api.py          # Endpoint truy vấn đọc từ Software Cache
├── benchmarks/
│   ├── run_bench.py           # Chạy test tải, đo responsiveness & token
│   └── telemetry.jsonl        # Log chi tiết từng request
└── docs/
    └── DESIGN_DRAFT.md        # Bản thiết kế tự tổng hợp kèm số liệu đo thực tế
```

---

## 3. Yêu cầu chi tiết từng module

### A. Mô phỏng Database (Synthetic DB)

- **Quy mô:** Mặc định sinh 2.000–5.000 CV và 30–50 JD vào SQLite (có đánh index) với `random_seed` cố định để tái lập.
- **Độ thực tế:** Sinh văn bản CV có độ dài biến thiên (300–1.500 token), trộn lẫn nhiễu thực tế (formatting lộn xộn, từ đồng nghĩa kỹ năng như `ReactJS`/`React`, `K8s`/`Kubernetes`, thiếu trường thông tin) để test độ bền của GBNF và bước chuẩn hóa.
- **Tách bảng rõ ràng:**
  - `raw_cvs`, `raw_jds` — văn bản thô + `content_hash` để làm incremental update.
  - `extracted_ir` — JSON chuẩn hóa sau khi qua SLM + `manifest_version`.
  - `match_cache` — ma trận điểm số đã tính sẵn từ cron job.

### B. Pinning Version & Reproducibility Logging

Mọi lần chạy đều phải đọc từ `configs/manifest.json` và ghi đính kèm vào `telemetry.jsonl` cũng như bảng `extracted_ir`:

```json
{
  "run_id": "2026-12-08-poc-v1",
  "engine": "llama.cpp-bXXXX (hoặc vllm-x.x.x)",
  "model_id": "Qwen2.5-3B-Instruct-Q4_K_M.gguf",
  "model_sha256": "<hash>",
  "prompt_version": "v1.0",
  "gbnf_sha256": "<hash>",
  "dataset_seed": 42
}
```

> **Nguyên tắc:** Khi đổi prompt, đổi GBNF hoặc nâng đời SLM, hệ thống tự nhận diện lệch hash để chỉ chạy lại đúng phần bị ảnh hưởng.

### C. Bộ Metric đo Responsiveness & Chi phí

Script `run_bench.py` cần chạy đối chứng tối thiểu 3 cấu hình:

1. `Raw + Verbose JSON`
2. `Structural Input + GBNF + KV-Cache`
3. `Software Cache Online Search`

và log đủ các chỉ số:

**Responsiveness (Độ phản hồi):**

- *Offline Extraction:* TTFT (thời gian prefill), TPOT (ms/token decode), Throughput (CV/phút).
- *Online Search / Matching:* Latency p50, p95, p99 (ms) khi truy vấn lọc Top-K trên 5.000 bản ghi và khi chạy bài toán phân bổ M–N.

**Hiệu quả Cache:**

- KV-Cache Hit Rate (% input token được tái sử dụng từ prefix).
- Software Cache Hit Rate (% truy vấn online không cần đụng vào SLM).

**Chi phí & Độ ổn định:**

- Tổng `input_tokens_uncached`, `input_tokens_cached`, `output_tokens` trên 1.000 CV.
- Schema Validity Rate (tỷ lệ parse JSON thành công mà không cần retry).

### D. Xuất bản thiết kế nháp (`docs/DESIGN_DRAFT.md`)

Yêu cầu agent viết sẵn một script cuối cùng đọc `manifest.json` và `telemetry.jsonl` để tự điền số liệu thật vào bản thiết kế nháp gồm 4 phần:

1. **Kiến trúc tổng thể:** Sơ đồ luồng dữ liệu 3 tầng (Batch Extraction → Heuristic/Metaheuristic → Cached Search) và điểm cắm vào Flowable/BPMN hiện tại.
2. **Thiết kế dữ liệu & GBNF:** Schema đầu vào rút gọn và cấu trúc IR đầu ra.
3. **Kết quả Benchmark:** Bảng so sánh độ trễ (p50/p95/p99), lượng token tiêu thụ và chi phí ước tính trên 1.000 CV.
4. **Kế hoạch tích hợp (Integration Checklist):** Các điểm cần xác nhận khi có quyền truy cập hệ thống (payload từ Flowable, tần suất chạy cron, cơ chế invalidation cache).

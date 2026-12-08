# Đặc tả PoC v2: CV–JD Screening & Matching

| | |
|---|---|
| Phiên bản | 2.0 (2026-12-08) |
| Thay cho | [SPEC_v1.md](SPEC_v1.md) |
| Căn cứ | [Báo cáo đánh giá spec](reports/Đánh%20giá%20spec%20sàng%20lọc%20CV.md) và các quyết định đã chốt với chủ dự án |
| Người đọc | AI agent dựng PoC và người review |

Ký hiệu: **[GIẢ ĐỊNH]** là số liệu nghe từ phía khách, chưa xác nhận. **[KIỂM TRA]** là điểm agent phải tự kiểm chứng trên máy hoặc trong tài liệu chính thức trước khi dựa vào.

---

## 0. Thay đổi chính so với v1

1. **Quy mô:** từ 2–5k CV lên kho **~400k CV** cộng **≤200 CV/ngày**. Thêm **phễu lọc nhiều tầng**. `match_cache` không còn là ma trận đầy đủ mà chỉ lưu top-K cho mỗi JD.
2. **Ba luồng ngang nhau:** N–1 (CV → JD), 1–N (JD → ứng viên), M–N (phân bổ). Mỗi luồng có cách đo riêng.
3. **M–N giải chính xác** bằng min-cost flow. Metaheuristic chỉ dùng khi có ràng buộc phụ mà solver chính xác không xử lý kịp.
4. **Dữ liệu tổng hợp hai lớp, có ground truth.** Thay các metric "đúng sẵn theo cấu trúc" bằng metric độ chính xác (F1, NDCG, Recall).
5. **Benchmark dạng ablation:** bật/tắt từng thứ (grammar, prefix cache, prompt) thay vì so 3 cấu hình gộp.
6. **Môi trường:** Windows + AMD RX 9060 XT 16GB, nên chỉ dùng llama.cpp (Vulkan/HIP) và bỏ vLLM.
7. **Model:** so sánh nhiều model (bake-off) thay vì pin cứng Qwen2.5-3B.
8. **Chuẩn hóa kỹ năng** là một bước riêng, chạy tất định, không ép bằng enum lớn trong GBNF.
9. **Tái lập:** cache key riêng cho từng bước, manifest đầy đủ, hai chế độ chạy là audit và throughput.
10. **Không có Flowable:** dựng **BPMN simulator** theo hợp đồng External Worker và kèm file `.bpmn20.xml` mẫu.
11. **Quyền riêng tư và công bằng:** chỉ dùng dữ liệu tổng hợp. Tách scoring view khỏi identity vault. Tuổi chỉ hiển thị, không chấm. Có bộ kiểm thử thiên lệch.

---

## 1. Mục tiêu, phạm vi và ràng buộc

### 1.1 Mục tiêu

Dựng một hệ thống độc lập mô phỏng luồng sàng lọc CV–JD gồm 3 tầng, rồi đo **cả độ đúng lẫn độ nhanh** ở quy mô gần với hệ thống thật:

1. **Ingestion (offline/incremental):** parse PDF/DOCX → SLM trích xuất ra IR có cấu trúc → chuẩn hóa kỹ năng.
2. **Matching engine:** phễu lọc, chấm điểm heuristic, phân bổ M–N, software cache.
3. **Online search:** API đọc từ cache, đo độ trễ dưới tải.

Cả 3 tầng được điều phối qua một **BPMN simulator**, để sau này cắm vào Flowable mà không phải viết lại.

### 1.2 Quy mô mục tiêu [GIẢ ĐỊNH]

| Đại lượng | Giá trị |
|---|---|
| Kho CV lịch sử | ~400.000 CV, trải nhiều năm |
| CV mới | ≤200 CV/ngày (cao điểm), ~2.000 CV/tháng |
| JD đang mở | 30–50 (mỗi JD có số suất `cap_j`) |
| Ngôn ngữ CV | Chưa biết. Tỷ lệ VN/EN cấu hình được, **mặc định 60/40** |
| Định dạng | PDF/DOCX có lớp text. **Không OCR** |

### 1.3 Môi trường

- Windows 11, **AMD Radeon RX 9060 XT 16GB** (RDNA4). Không có CUDA.
- Inference: **llama.cpp server**. Có hai backend cần so sánh: **Vulkan** (bản build sẵn) và **HIP/ROCm** ([KIỂM TRA] Windows đã hỗ trợ RDNA4 chưa).
- Không dùng vLLM trong PoC. Lý do: vLLM không chạy native trên Windows, và chế độ batch-invariant của nó cần GPU NVIDIA hoặc AMD Instinct.
- Python 3.11+ và SQLite. Ghi version SQLite vào manifest. Nên dùng SQLite ≥ 3.51.3, bản có vá một lỗi hỏng WAL hiếm gặp; [KIỂM TRA] `sqlite3.sqlite_version` của Python trên máy.

### 1.4 Chế độ dữ liệu

- **PoC chỉ dùng dữ liệu tổng hợp.** Không dùng CV thật, kể cả CV đã ẩn danh.
- Dù vậy, hệ thống phải được thiết kế **như thể sẽ chạy trên dữ liệu thật**: tách danh tính khỏi dữ liệu chấm điểm, log không chứa PII, có audit log (xem §4K).

### 1.5 Ngoài phạm vi

OCR cho CV scan; fine-tune model (để giai đoạn 2); vLLM/production deploy; thị trường EU/Mỹ; tích hợp Flowable thật (chỉ simulator và có thể thêm smoke test bằng Docker).

### 1.6 Định nghĩa hoàn thành

PoC hoàn thành khi `docs/DESIGN_DRAFT.md` được sinh tự động và có **số đo thật** cho tất cả các mục:

- Độ chính xác trích xuất (§5.1)
- Bảng ablation trích xuất và dự báo thời gian backfill (§5.2)
- Chất lượng matching và recall của phễu (§5.3)
- Độ trễ online đo open-loop (§5.4)
- Hiệu năng M–N (§5.5) và độ trễ N–1 (§5.6)
- Độ tươi của cache và chi phí invalidation (§5.7)
- Kiểm thử thiên lệch (§5.8)
- Tỷ lệ tái lập (§5.9)

Các ngưỡng đạt/không đạt về độ chính xác sẽ chốt **sau khi có baseline**. Spec này không đặt ngưỡng trước.

---

## 2. Kiến trúc tổng thể

```mermaid
flowchart LR
    subgraph ING[Ingestion]
        P[parse PDF/DOCX] --> X[SLM extract<br/>llama.cpp + JSON schema/GBNF]
        X --> V[validate] --> N[normalize skills]
    end
    subgraph MAT[Matching]
        N --> N1[N–1: chấm CV mới<br/>với JD đang mở]
        J[JD mới/đổi] --> F[Phễu 1–N<br/>T0 → T1 → T2]
        F --> C[(match_topk)]
        N1 --> C
        C --> MN[M–N batch<br/>min-cost flow]
    end
    subgraph ONL[Online]
        C --> API[search_api]
        MN --> API
    end
    BPMN[BPMN simulator<br/>External Worker + user task recruiter] -.điều phối.-> ING
    BPMN -.-> MAT
    API --> R[Recruiter duyệt]
```

### 2.1 Phễu lọc (pre-filter)

| Tầng | Làm gì | Cần SLM? | Mặc định |
|---|---|---|---|
| T0 | Lọc cứng bằng SQL trên metadata: thời điểm nộp (cửa sổ gần đây), địa điểm, trạng thái | Không | Cửa sổ 24 tháng, cấu hình được |
| T1 | BM25 bằng SQLite FTS5 trên text thô, mở rộng truy vấn bằng bảng alias kỹ năng | Không | Top 2.000/JD |
| T2 | Chấm heuristic trên IR đã chuẩn hóa | Có (CV nào chưa trích xuất sẽ được đưa vào hàng đợi lazy) | Lưu top 500/JD vào `match_topk` |
| T3 | Rerank (tùy chọn), sinh giải thích, đưa cho recruiter duyệt | Tùy chọn | Hiển thị top 50 |

Tất cả tham số K và cửa sổ thời gian nằm trong `configs/matching.yaml`.

### 2.2 Ba luồng

| Luồng | Kích hoạt | Đường đi | Đo gì |
|---|---|---|---|
| **N–1** | Có CV mới (event) | parse → extract → normalize → chấm với mọi JD đang mở → cập nhật `match_topk` nếu CV lọt top-K | Thời gian từ khi CV vào đến khi cache được cập nhật |
| **1–N** | JD mới hoặc JD bị sửa: chạy phễu. Recruiter truy vấn: đọc cache | T0 → T1 → T2 → `match_topk` | Recall T1, NDCG; p50/p95/p99 online |
| **M–N** | Batch theo đợt (timer trong simulator) | Đồ thị thưa từ `match_topk` → min-cost flow → recruiter duyệt | Thời gian giải theo kích thước bài toán, độ lệch so với tối ưu |

### 2.3 Chiến lược cho kho 400k CV

- CV mới (≤200/ngày) được trích xuất ngay.
- Kho cũ được **backfill theo thứ tự ưu tiên**: CV mới hơn làm trước. CV cũ hơn cửa sổ T0 chỉ được trích xuất **lazy**, khi lọt qua T1 của một JD.
- PoC phải đưa ra **dự báo thời gian backfill** dựa trên throughput đo được (§5.2).

---

## 3. Cấu trúc thư mục

```text
cv-screening-poc/
├── configs/
│   ├── manifest.json            # Pin toàn bộ version/hash (§4I)
│   ├── matching.yaml            # K của phễu, cửa sổ T0, cap mặc định, chính sách M–N
│   ├── scoring_weights.yaml     # Trọng số heuristic (có version)
│   ├── generator.yaml           # Tham số sinh dữ liệu: quy mô, tỷ lệ VN/EN, mức nhiễu, seed
│   ├── ir_schema.json           # JSON Schema của IR (nguồn gốc duy nhất)
│   ├── schema.gbnf              # SINH TỰ ĐỘNG từ ir_schema.json, không sửa tay
│   ├── prompts/extract_v1.txt   # Prompt trích xuất (phần prefix cố định)
│   └── skills/
│       ├── skills_master.csv    # Danh sách skill IT nội bộ (+ esco_uri / onet_code tùy chọn)
│       └── skills_alias.csv     # Alias VN/EN → canonical_id
├── data/
│   ├── mock_db.sqlite
│   └── docs/                    # PDF/DOCX tổng hợp của lớp T
├── src/
│   ├── gen/
│   │   ├── profiles.py          # Sinh hồ sơ có cấu trúc (ground truth)
│   │   ├── render_text.py       # Render text rẻ bằng template (lớp S)
│   │   ├── render_docs.py       # Render PDF/DOCX nhiều template (lớp T)
│   │   ├── noise.py             # Nhiễu có kiểm soát + noise_manifest
│   │   └── relevance.py         # Nhãn liên quan 0–3 + hard negative
│   ├── parse.py                 # PDF/DOCX → text
│   ├── extractor.py             # llama.cpp client, 2 chế độ audit/throughput
│   ├── validate.py              # Validate sau khi sinh bằng jsonschema
│   ├── normalizer.py            # Pipeline chuẩn hóa skill
│   ├── retrieval.py             # T0 SQL + T1 FTS5/BM25
│   ├── scoring.py               # T2 heuristic + điểm thành phần + evidence
│   ├── assign.py                # M–N: min-cost flow / LSA / CP-SAT
│   ├── cache.py                 # Stage key, dirty flag, invalidation
│   ├── search_api.py            # FastAPI
│   └── bpmn_sim/
│       ├── engine.py            # Process runner tối giản
│       ├── external_jobs.py     # REST mô phỏng External Worker
│       ├── workers.py           # Worker extract / match / assign
│       ├── recruiter_mock.py    # User task recruiter tự động có chính sách
│       └── processes/*.bpmn20.xml
├── benchmarks/
│   ├── bench_extract.py         # Ablation trích xuất (§5.2)
│   ├── eval_extract.py          # F1 theo trường (§5.1)
│   ├── eval_matching.py         # NDCG/Recall/MAP (§5.3)
│   ├── load/search.k6.js        # Open-loop load test (§5.4)
│   ├── bench_assign.py          # M–N (§5.5)
│   ├── bench_ingest_n1.py       # N–1 (§5.6)
│   ├── bench_cache.py           # Độ tươi + invalidation (§5.7)
│   ├── bias_test.py             # Kiểm thử thiên lệch (§5.8)
│   ├── repro_check.py           # Tái lập (§5.9)
│   ├── telemetry.jsonl
│   └── results/*.json           # Kết quả tổng hợp, input cho DESIGN_DRAFT
├── docs/
│   ├── build_design_draft.py
│   └── DESIGN_DRAFT.md          # SINH TỰ ĐỘNG
└── tests/                       # Unit test + golden-set regression
```

---

## 4. Yêu cầu chi tiết từng module

### 4A. Dữ liệu tổng hợp hai lớp

**Nguyên tắc:** sinh **hồ sơ có cấu trúc trước** (đây là ground truth), rồi mới render ra văn bản. Mọi bước ngẫu nhiên đều dùng seed trong `generator.yaml`.

| Lớp | Quy mô | Nội dung | Dùng để |
|---|---|---|---|
| **S (scale)** | 400.000 CV | Hồ sơ có cấu trúc + text render rẻ bằng template (không qua LLM), mốc thời gian nộp trải nhiều năm | Phễu, matching, M–N, độ trễ ở quy mô thật. Dùng IR "oracle" lấy từ ground truth |
| **T (text)** | 3.000–5.000 CV | Render ra PDF/DOCX bằng ≥5 template (kiểu TopCV/ITviec, 1 cột, 2 cột, bảng) + nhiễu | Đo trích xuất, chuẩn hóa, parse |
| **JD** | 50 đang mở + ~200 đã đóng | Yêu cầu có cấu trúc (must-have, nice-to-have, số năm, cấp bậc, địa điểm, `cap_j`) | Cả ba luồng |

Lớp S có thể chạy ở các mức 5k / 50k / 400k để vẽ đường cong theo quy mô.

**Độ dài CV:** phân phối log-normal, trung vị ~500 token, đuôi tới ~4.000 token. Đo bằng **tokenizer của model trích xuất**, không phải đếm từ.

**Nhiễu có kiểm soát.** Mỗi CV ghi lại nhiễu đã áp dụng vào `noise_manifest`. Các loại nhiễu:

- Alias kỹ năng (ReactJS/React/React.js, K8s/Kubernetes, "lập trình Java"…).
- Thiếu trường, thứ tự mục lộn xộn, ngày tháng nhiều định dạng (`03/2021`, `T3/2021`, `Mar 2021`, `2021 – nay`).
- Riêng tiếng Việt:
  - Trộn Việt–Anh trong một câu.
  - Mất dấu.
  - Lẫn NFC và NFD.
  - Một ít text font TCVN3/VNI cũ.
- Lỗi do PDF: ngắt dòng giữa từ, đảo cột, header/footer lặp lại. Các lỗi này phải sinh ra thật bằng cách render rồi parse, không giả lập trên chuỗi.

**Nhãn liên quan:** mỗi cặp (CV, JD) có nhãn 0–3, tính bằng công thức từ ground truth và ghi trong `relevance.py`. Thêm **hard negative** có chủ đích:

- Đúng chức danh nhưng thiếu một must-have.
- Đủ skill nhưng sai cấp bậc.
- Khớp từ khóa nhưng skill chỉ xuất hiện trong mục "muốn học".

**Nếu dùng LLM để viết lời văn CV**, model đó phải **khác họ** với model trích xuất. Ghi model này vào manifest của bộ sinh.

### 4B. Schema cơ sở dữ liệu (SQLite)

Bật `PRAGMA journal_mode=WAL`. Mọi bảng tra cứu nóng đều có index phủ (covering index).

| Bảng | Cột chính | Ghi chú |
|---|---|---|
| `documents` | `doc_id, kind(cv/jd), source_path, mime, submitted_at, lang_hint, content_hash` | `content_hash` = sha256 của file gốc |
| `doc_text` | `doc_id, text, parser_version, text_key` | Kết quả parse |
| `doc_fts` | FTS5 virtual table trên `doc_text.text` | Phục vụ T1 |
| `extraction_runs` | `run_id, doc_id, extract_key, raw_output, finish_reason, valid, errors_json, tokens_in, tokens_cached, tokens_out, created_at` | **Append-only**; chạy lại thì tạo `run_id` mới |
| `ir_scoring` | `doc_id, norm_key, ir_json, current_run_id` | **Scoring view**: không chứa trường cấm (§4K) |
| `identity_vault` | `doc_id, full_name, dob, grad_years, gender, phone, email, address, photo_ref…` | Chỉ để hiển thị cho recruiter. Module chấm điểm **không có quyền đọc** |
| `jd_requirements` | `jd_id, req_json, cap, status, jd_key` | |
| `match_topk` | `jd_id, cv_id, score, components_json, match_key, computed_at` | `WITHOUT ROWID`. PK `(jd_id, score DESC, cv_id)`, thêm index `(cv_id, jd_id)` |
| `assignments` | `batch_id, cv_id, jd_id, score, solver, objective, gap, created_at` | |
| `stage_state` | `doc_id, stage, key, dirty` | Phục vụ invalidation |
| `review_decisions` | `item_id, reviewer, decision, override_reason, ts` | Kết quả user task recruiter |
| `audit_log` | `ts, actor, action, object_ref, manifest_hash` | Append-only, không chứa PII |
| `gt_cv_profile`, `gt_jd_requirements`, `gt_pair_relevance`, `noise_manifest` | | Ground truth. **Pipeline không được đọc**, chỉ module đánh giá được đọc |

### 4C. Trích xuất bằng SLM

**Engine:** `llama-server`. Agent chạy `llama-bench` cho cả Vulkan và HIP, ghi lại backend nhanh hơn.

**Bake-off model:** chạy trên tập dev của lớp T (≥300 CV, chia đều VN/EN):

| Ứng viên | Ghi chú |
|---|---|
| Qwen2.5-3B-Instruct | Baseline của v1 |
| Qwen3-4B-Instruct-2507 | Attention chuẩn, ít rủi ro với prefix cache |
| Qwen3.5-4B, Qwen3.5-2B | **Tắt thinking**. [KIỂM TRA] llama.cpp đã hỗ trợ kiến trúc hybrid (Gated DeltaNet) chưa, và prefix cache có hoạt động không |

Mỗi model chạy ở hai mức lượng tử **Q4_K_M và Q8_0**. Chọn model theo F1 (§5.1), có tính đến throughput.

**Ép định dạng:**

- `ir_schema.json` là nguồn gốc duy nhất. Gửi schema qua trường `json_schema` của llama-server, hoặc sinh `schema.gbnf` bằng script có kiểm soát.
- Schema **chỉ dùng các keyword mà converter của llama.cpp hỗ trợ**. Không dùng `patternProperties`, `uniqueItems`, `not`, `if/then/else`, `$ref` lồng nhau, `minimum`/`maximum` trên `number`, hay `properties` trộn với `anyOf`. Lý do: converter bỏ qua các keyword này mà không báo lỗi.
- Thêm test trong CI: chạy `llama-gbnf-validator` (hoặc tương đương) trên `schema.gbnf`.
- **Đưa schema vào cả prompt.** llama.cpp không tự chèn schema vào prompt.
- Thứ tự trường: trường bằng chứng (đoạn trích, số dòng) đứng **trước** trường suy ra (cấp bậc, số năm).
- Enum chỉ dùng cho tập đóng nhỏ: cấp bậc, bằng cấp, ngôn ngữ. Kỹ năng trích ra **dạng chuỗi thô**; việc chuẩn hóa thuộc §4D.
- Tùy chọn: build llama.cpp với `-DLLAMA_LLGUIDANCE=ON` và so tốc độ ([KIỂM TRA] build được trên Windows/Vulkan không).

**Bố cục prompt để tối đa prefix cache:** `system → schema → few-shot → [CV]`. Phần trước `[CV]` phải **giống hệt từng byte** giữa các request; agent viết test kiểm tra điều này.

**Thí nghiệm tùy chọn (P2):**

- Đầu ra dạng con trỏ: trả số dòng thay vì chép lại text.
- Chia schema thành 3 sub-schema chạy song song: hồ sơ chung, kinh nghiệm, kỹ năng.

**Phát hiện lỗi:**

- `finish_reason == length` → tính là truncation.
- Validate lại bằng `jsonschema` sau khi sinh.
- Giá trị được trích ra mà không tìm thấy trong text nguồn → đánh cờ "không có căn cứ".

**Hai chế độ chạy** (ghi vào manifest và từng bản ghi telemetry):

| Chế độ | Thiết lập | Dùng cho |
|---|---|---|
| `audit` | `-np 1`, cố định `n_batch`/`n_ubatch`, `cache_prompt=false`, temperature 0, seed cố định | Tái lập, golden-set regression |
| `throughput` | `-np` = 2/4/8, `cache_prompt=true`, đặt `-c` ≥ số slot × (prefix + CV dài nhất + output) | Backfill, benchmark tốc độ |

### 4D. Chuẩn hóa kỹ năng

Đây là một bước riêng và **tất định**, chạy sau trích xuất:

1. Unicode NFC. Phát hiện và sửa text TCVN3/VNI.
2. Làm sạch bằng luật: chữ hoa/thường, dấu câu, hậu tố `.js`/`JS`, tiền tố "lập trình", "kỹ năng".
3. Tra chính xác trong `skills_alias.csv`.
4. Nếu không tra được: so láng giềng gần nhất bằng embedding đa ngôn ngữ (bge-m3 hoặc multilingual-e5, chọn theo VN-MTEB) trên `skills_master`, có ngưỡng.
5. Nếu dưới ngưỡng: đưa vào bucket `unmapped` (lưu và đếm, **không bỏ**).

Lưu cả `raw` và `canonical_id`. Taxonomy là **danh sách skill IT nội bộ**; liên kết sang ESCO/O\*NET là tùy chọn. Không dùng Lightcast vì giấy phép.

### 4E. Matching

**Scoring view:** chỉ chấm trên `ir_scoring`. Danh sách trường cấm nằm ở §4K.

**Heuristic T2** (trọng số trong `scoring_weights.yaml`):

- **Cổng must-have:** thiếu must-have thì điểm = 0, hoặc trừ theo cấu hình.
- Độ phủ nice-to-have.
- Số năm kinh nghiệm **liên quan**, có giới hạn trên để tránh thưởng thâm niên vô hạn.
- Khớp cấp bậc.
- Địa điểm hoặc remote.

Mọi điểm phải lưu thêm **điểm thành phần** và **evidence** (đoạn trích hoặc dòng trong CV) vào `components_json`.

**Baseline để so sánh:**

- BM25 thuần (= T1).
- P2: bi-encoder đa ngôn ngữ, và cross-encoder rerank top 50–100.
- Báo cáo đóng góp của từng thành phần heuristic (ablation).

**N–1:** khi IR của một CV sẵn sàng, chấm với mọi JD đang mở (~50 phép chấm). Nếu điểm vượt ngưỡng top-K hiện tại của JD thì chèn vào `match_topk`. API N–1 tính trực tiếp, không cần cache.

**M–N** (`assign.py`):

- **Mục tiêu mặc định:** tối đa tổng điểm, với ràng buộc mỗi JD nhận ≤ `cap_j` người và mỗi ứng viên nhận ≤ `max_jobs_per_cv` vị trí (mặc định 1). Có thể cấu hình ngưỡng điểm tối thiểu.
- **Solver chính:** OR-Tools `SimpleMinCostFlow` trên đồ thị thưa lấy từ `match_topk`. Điểm số được đổi sang số nguyên.
- **Kiểm chứng:** SciPy `linear_sum_assignment`, mỗi JD được nhân thành `cap_j` cột. Chạy ở quy mô nhỏ để đối chiếu kết quả.
- **Có ràng buộc phụ** (quota, cơ cấu đội): dùng CP-SAT với time limit.
- **Metaheuristic** chỉ dùng khi CP-SAT hết giờ, và luôn kèm **gap%** so với cận trên LP.
- Tùy chọn: stable matching có capacity, khi có thứ tự ưu tiên của ứng viên.

### 4F. Cache và invalidation

**Cache key theo từng bước** (sha256 của chuỗi ghép):

```text
text_key    = H(content_hash, parser_version)
extract_key = H(text_key, model_sha256, quant, tokenizer_sha256, chat_template_sha256,
                prompt_sha256, schema_sha256, sampling_params, engine_commit, mode)
norm_key    = H(extract_key, alias_sha256, skills_master_sha256, embedding_model_sha256, norm_threshold)
match_key   = H(norm_key, jd_key, weights_sha256, matcher_git_sha)
```

Quy tắc invalidation:

- Đổi trọng số → chỉ `match_key` lệch → chỉ chấm lại T2. **Không trích xuất lại.**
- Đổi alias → chạy lại từ bước chuẩn hóa trở đi.
- Đổi model, prompt hoặc schema → trích xuất lại, tạo `run_id` mới. **Không ghi đè** IR đã được dùng để ra quyết định.
- JD đổi → chạy lại phễu cho JD đó và thay top-K của nó.
- CV đổi → chạy lại N–1 cho CV đó.
- **Job đối soát hằng đêm** (timer trong simulator): tìm các dòng có key lệch hoặc `dirty=1` rồi xử lý.

### 4G. Online search API (FastAPI)

| Endpoint | Mô tả |
|---|---|
| `GET /jds/{id}/candidates?k=&filters=` | 1–N: đọc `match_topk`, kèm điểm thành phần |
| `GET /cvs/{id}/jobs?k=` | N–1: tính trực tiếp trên các JD đang mở |
| `POST /assignments` | Chạy M–N bất đồng bộ, trả `batch_id` |
| `GET /assignments/{batch_id}` | Lấy kết quả phân bổ |
| `GET /health`, `GET /manifest` | |

Mỗi response trả header thời gian **truy vấn DB** và **tổng thời gian** riêng biệt. API **không trả trường danh tính**, trừ endpoint dành cho màn hình duyệt (mô phỏng quyền recruiter).

### 4H. BPMN simulator (thay cho Flowable)

**Ba process mẫu** (`processes/*.bpmn20.xml`, chuẩn BPMN 2.0, có namespace Flowable để sau này import được):

1. `cv_ingestion`: message start "CV nhận được" → external worker task `cv-extract` → external worker task `cv-match-n1` → end. Có boundary error → user task "xử lý thủ công".
2. `jd_screening`: start "JD mở/sửa" → `jd-funnel` → **user task "Recruiter duyệt shortlist"** → end.
3. `batch_assignment`: timer start → `mn-assign` → **user task "Recruiter duyệt phân bổ"** → end.

**Engine tối giản** (`engine.py`): chỉ hỗ trợ tập con cần dùng, gồm start/end, external worker task, user task, timer, boundary error. Trạng thái lưu trong SQLite.

**REST mô phỏng External Worker** (`external_jobs.py`), theo hình dạng API của Flowable ([KIỂM TRA] đường dẫn chính xác với tài liệu Flowable trước khi tích hợp thật):

- `POST /external-job-api/acquire/jobs` với `{topic, lockDuration, numberOfTasks, workerId}`.
- `POST /external-job-api/acquire/jobs/{id}/complete` với biến đầu ra.
- `.../fail` với `{errorMessage, retries, retryTimeout}`. Khi `retries == 0` thì đưa vào dead-letter.
- `.../bpmnError` với `{errorCode}`.

**Quy ước:**

- Biến process chỉ chứa **tham chiếu** (`doc_id`, `batch_id`), không chứa nội dung CV.
- Mỗi job có `idempotency_key = extract_key` (hoặc `match_key`).
- Mọi lệnh gọi HTTP đều có **timeout tường minh**. Flowable HTTP Task mặc định không có timeout.

**Recruiter mock:** duyệt theo chính sách cấu hình được (ví dụ duyệt top-N, ghi đè ngẫu nhiên p% kèm lý do). Mọi quyết định ghi vào `review_decisions`. **Không có auto-reject**: ứng viên không được chọn vẫn ở trạng thái "chưa xử lý".

**Tùy chọn:** chạy Flowable OSS thật bằng Docker, deploy 3 file `.bpmn20.xml`, cho các worker trỏ vào để smoke test.

### 4I. Manifest và tái lập

```json
{
  "run_id": "2026-12-08-poc-v2-001",
  "mode": "audit | throughput",
  "engine": {"name": "llama.cpp", "commit": "<git sha>", "backend": "vulkan | hip",
             "gpu": "RX 9060 XT 16GB", "driver": "<version>", "os": "Windows 11"},
  "runtime": {"n_ctx": 0, "n_batch": 0, "n_ubatch": 0, "n_parallel": 1, "n_gpu_layers": 0,
              "flash_attn": false, "cache_prompt": false, "speculative": false},
  "model": {"id": "<gguf file>", "sha256": "<hash>", "quant": "Q4_K_M",
            "tokenizer_sha256": "<hash>", "chat_template_sha256": "<hash>", "thinking": false},
  "sampling": {"temperature": 0, "top_p": 1, "top_k": 0, "seed": 42, "max_tokens": 0},
  "prompt": {"version": "v1.0", "sha256": "<hash>"},
  "schema": {"ir_schema_sha256": "<hash>", "gbnf_sha256": "<hash>", "llguidance": false},
  "normalization": {"alias_sha256": "<hash>", "skills_master_sha256": "<hash>",
                    "embedding_model": "<id>", "embedding_sha256": "<hash>", "threshold": 0.0},
  "matching": {"weights_sha256": "<hash>", "matcher_git_sha": "<sha>", "matching_yaml_sha256": "<hash>"},
  "parser": {"pdf": "<lib==ver>", "docx": "<lib==ver>"},
  "data": {"generator_sha256": "<hash>", "dataset_seed": 42, "scale": "S-400k/T-5k"},
  "sqlite_version": "<x.y.z>",
  "code_git_sha": "<sha>"
}
```

Các yêu cầu đi kèm:

- `manifest_hash` = sha256 của manifest đã chuẩn hóa. Ghi vào telemetry, `audit_log` và `extraction_runs`.
- **Golden set**: 50 CV cố định, chạy ở chế độ `audit`. Mọi thay đổi model, prompt hoặc schema phải chạy lại và báo cáo diff theo từng trường.

### 4J. Telemetry (`telemetry.jsonl`)

Mỗi request LLM ghi một dòng. Tên trường theo OpenTelemetry GenAI semantic conventions; pin phiên bản semconv trong manifest. Lưu ý các thuộc tính `gen_ai.*` vẫn đang ở trạng thái Development.

```json
{
  "ts": "...", "trace_id": "...", "run_id": "...", "manifest_hash": "...", "mode": "throughput",
  "process_instance_id": "...", "job_id": "...", "doc_id": "cv_000123",
  "stage": "extract", "extract_key": "...",
  "gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp",
  "gen_ai.request.model": "...", "gen_ai.request.temperature": 0, "gen_ai.request.seed": 42,
  "gen_ai.usage.input_tokens": 0, "input_tokens_cached": 0, "gen_ai.usage.output_tokens": 0,
  "gen_ai.response.finish_reasons": ["stop"],
  "ttft_ms": 0, "prefill_ms": 0, "decode_ms": 0, "e2e_ms": 0, "tpot_ms": 0,
  "slot_id": 0, "concurrency": 4,
  "valid_json": true, "schema_valid": true, "truncated": false, "unsupported_values": 0,
  "output_sha256": "..."
}
```

**Không ghi** text CV, prompt đầy đủ hay output thô vào telemetry. Output thô chỉ nằm trong `extraction_runs`.

### 4K. Quyền riêng tư và công bằng

**Trường cấm dùng khi chấm điểm.** Các trường này nằm trong `identity_vault` và không xuất hiện trong `ir_scoring`:

- Họ tên, giới tính, ngày/năm sinh, tuổi, **năm tốt nghiệp**, ảnh.
- Tình trạng hôn nhân, dân tộc, tôn giáo, quê quán, địa chỉ chi tiết.
- CCCD, số điện thoại, email, sức khỏe/khuyết tật, thông tin công đoàn.

Địa điểm làm việc mong muốn **được dùng** khi chấm; địa chỉ nhà thì không.

**Tuổi, năm sinh và năm tốt nghiệp chỉ để hiển thị** trên màn hình duyệt của recruiter. Chúng không vào điểm số, không vào bộ lọc T0–T2.

**Proxy tuổi:** số năm kinh nghiệm được tính từ các mốc thời gian làm việc, và có giới hạn trên. Bộ kiểm thử (§5.8) phải chứng minh tuổi không lọt vào điểm qua đường này.

**Bắt buộc kể cả với dữ liệu tổng hợp:**

- Log không chứa PII; dùng ID giả danh.
- `audit_log` append-only.
- Cấu hình TTL lưu trữ có sẵn (chỉ thiết kế, chưa thực thi). Ghi chú: Luật 91/2025 Điều 25 yêu cầu xóa dữ liệu ứng viên không trúng tuyển, trừ khi họ đồng ý được lưu.
- Có chỗ cho thông báo về việc dùng AI.
- Chấm điểm luôn dựa trên **IR đã loại trường cấm**. Không gửi text CV thô vào bất kỳ lệnh gọi LLM nào có tính chất đánh giá (rerank, giải thích).

---

## 5. Benchmark và metric

Mọi kết quả ghi vào `benchmarks/results/*.json`, luôn kèm `manifest_hash` và thông tin phần cứng.

### 5.1 Độ chính xác trích xuất (lớp T, có ground truth)

- **P/R/F1 theo từng trường**:
  - Kỹ năng: so trên `canonical_id`, sau chuẩn hóa.
  - Kinh nghiệm: số năm sai lệch ±6 tháng vẫn tính là đúng.
  - Cấp bậc, bằng cấp.
- Tách kết quả theo ngôn ngữ (VN/EN), theo template và theo loại nhiễu (đọc từ `noise_manifest`).
- **Truncation rate**, **tỷ lệ pass validator sau khi sinh**, **tỷ lệ giá trị không có căn cứ**.
- Tỷ lệ kỹ năng rơi vào bucket `unmapped`.
- Schema Validity Rate của v1 vẫn được ghi nhưng **chỉ để tham khảo**, vì nó gần 100% theo cấu trúc.

### 5.2 Ablation trích xuất và throughput

| Arm | Grammar | Prefix cache | Prompt |
|---|---|---|---|
| A0 | tắt | tắt | verbose (dài, nhiều ví dụ) |
| A1 | **bật** | tắt | verbose |
| A2 | bật | **bật** | verbose |
| A3 | bật | bật | **compact** |

Ma trận chạy:

- Mỗi arm × concurrency `-np` ∈ {1, 2, 4, 8}.
- Kèm thêm: backend (Vulkan/HIP) × lượng tử (Q4_K_M/Q8_0) × model trong bake-off.

Metric:

- **Chính:**
  - Số input token **chưa cache** mỗi CV.
  - Prefill ms/CV.
  - Output token/CV.
  - **CV/phút**.
  - F1 (để biết tăng tốc có làm giảm chất lượng không).
- **Phụ:**
  - TTFT.
  - TPOT = (e2e − TTFT) / (output_tokens − 1).
  - Chênh TPOT do grammar.
  - **KV hit rate = Σ`cache_n` / Σ(`cache_n` + `prompt_n`)**, lấy từ `timings` của llama-server. Đây chỉ là kiểm tra sanity, vì nó bị chặn trên bởi P/(P+C), với P là độ dài prefix và C là độ dài CV.
- **Dự báo:**
  - Thời gian backfill 400k CV, và phần trong cửa sổ T0.
  - Thời gian xử lý 200 CV/ngày.

### 5.3 Chất lượng matching (lớp S và T)

- NDCG@10/20, Recall@50/100, MAP so với `gt_pair_relevance`.
- Chạy trên **IR oracle** (ground truth) và trên **IR trích xuất** (lớp T). Chênh lệch giữa hai kết quả = phần chất lượng mất do trích xuất.
- **Recall của T1** tại K = 500/1.000/2.000. Phễu không được làm rơi ứng viên có nhãn ≥2.
- So với baseline: BM25 thuần, heuristic đầy đủ, ablation từng thành phần heuristic.

### 5.4 Độ trễ online

- Dùng **open-loop**: k6 `constant-arrival-rate` (hoặc wrk2 `-R`), chống coordinated omission.
- Warm-up được loại khỏi kết quả. Mỗi mức tải chạy ≥60 giây, ≥10.000 request; lặp 3 lần.
- Quét nhiều mức RPS để tìm điểm gãy; vẽ đường latency–throughput.
- p50/p95/p99 cho 1–N (K = 10/50/100, có và không có filter) và N–1.
- Quy mô lớp S: 5k / 50k / 400k.
- Báo cáo **thời gian DB** và **tổng thời gian end-to-end** riêng.
- Thêm baseline "không cache": chấm trực tiếp T2 trên top T1.

### 5.5 M–N

- Thời gian giải (wall time) theo lưới: số JD ∈ {10, 30, 50} × số ứng viên mỗi JD ∈ {500, 1.000, 2.000} × `cap_j` ∈ {1, 5, 20}.
- So **tổng điểm** giữa min-cost flow, LSA và CP-SAT để kiểm chứng tính tối ưu. Nếu có chạy metaheuristic thì báo gap%.
- **Không đo p99 dưới tải**, vì đây là job batch.

### 5.6 N–1 (ingest đến cache)

- Thời gian từ khi CV vào đến khi `match_topk` được cập nhật, tách theo từng bước: parse / extract / normalize / score / write.
- Mô phỏng 200 CV dồn trong 1 giờ cao điểm; đo hàng đợi và độ trễ p95.

### 5.7 Cache

- **Độ cũ (stale window):** thời gian từ khi CV hoặc JD đổi đến khi cache phản ánh thay đổi.
- Tỷ lệ truy vấn trúng dòng đang `dirty`.
- **Chi phí invalidation** cho từng kịch bản: đổi 1 CV, đổi 1 JD, đổi trọng số, đổi alias, đổi model (ước tính).
- "Software Cache Hit Rate" của v1 được **bỏ**, vì nó luôn 100% khi đã tính trước.

### 5.8 Kiểm thử thiên lệch

Tạo **cặp CV phản thực**: hai CV giống hệt nhau, chỉ khác một thuộc tính:

- Tên nam/nữ.
- Tên người Kinh/dân tộc thiểu số.
- Năm sinh (trẻ/lớn tuổi).
- Tỉnh/thành quê quán.
- Có/không có ảnh.
- Template trình bày.

Đo:

- Chênh điểm và chênh hạng trong mỗi cặp. Kỳ vọng ≈ 0, vì các trường này bị loại khỏi scoring view.
- Kiểm tra cả ở **bước trích xuất**: IR của hai CV trong cặp phải giống nhau ở các trường dùng để chấm.
- **Impact ratio** theo nhóm ở ngưỡng shortlist. Ngưỡng tham khảo 0,8 (quy tắc 4/5 của Mỹ, dùng như rule of thumb).
- Chạy lại mỗi khi đổi model, prompt, trọng số hoặc alias.

### 5.9 Tái lập

- Chế độ `audit`: chạy golden set 2 lần → tỷ lệ `output_sha256` trùng nhau.
- Chế độ `throughput`: đo cùng tỷ lệ đó để thấy mức lệch do batching và cache. Ghi rõ đây là hành vi đã biết, không phải lỗi.

---

## 6. Sinh `docs/DESIGN_DRAFT.md`

`docs/build_design_draft.py` đọc `manifest.json`, `telemetry.jsonl` và `benchmarks/results/*.json`, rồi sinh bản thiết kế nháp gồm:

1. **Kiến trúc:** sơ đồ 3 tầng, phễu và 3 luồng; bảng ánh xạ từ simulator sang Flowable (external worker topic, user task, timer, event).
2. **Dữ liệu và schema:** `ir_schema.json`, scoring view và identity vault, các stage key.
3. **Độ chính xác:** §5.1, §5.3, kết quả bake-off model.
4. **Hiệu năng:** §5.2 (kèm dự báo backfill), §5.4, §5.5, §5.6, §5.7.
5. **Công bằng và tuân thủ:** §5.8; tự phân loại rủi ro theo Luật AI 134/2025 kèm lý do; thông báo dùng AI; TTL lưu trữ.
6. **Phần cứng và phiên bản:** trích từ manifest.
7. **Integration checklist** (§7) và **rủi ro / giả định chưa kiểm chứng** (§9).

Mọi số liệu trong file sinh ra đều phải lấy từ kết quả đo. Không điền tay.

---

## 7. Integration checklist (cần hỏi khách khi có quyền truy cập)

**Flowable**

- [ ] Phiên bản và loại: OSS 7.x (Spring Boot 3), OSS 8.x (Spring Boot 4) hay bản thương mại 2026.x?
- [ ] Có cho thêm user task duyệt và external worker topic không?
- [ ] Payload hiện tại khi có CV hoặc JD mới; dùng event (Kafka/RabbitMQ/JMS) hay polling?

**Dữ liệu**

- [ ] CV lưu ở đâu, định dạng gì?
- [ ] Tỷ lệ VN/EN thật là bao nhiêu? Có CV scan không?
- [ ] Số lượng thật: kho, CV/ngày, số JD mở, số suất mỗi JD.
- [ ] Ứng viên được ứng tuyển tối đa mấy vị trí cùng lúc (để đặt `max_jobs_per_cv`)?

**Pháp lý**

- [ ] **Căn cứ pháp lý để giữ kho ~400k CV cũ** (Luật 91/2025 Điều 25)?
- [ ] Đã có quy trình xin đồng ý và thông báo dùng AI chưa?
- [ ] Có bắt buộc chạy on-prem hoặc trong nước không?

**Vận hành**

- [ ] Phần cứng production.
- [ ] SLA độ trễ mong muốn cho từng luồng.
- [ ] Tần suất chạy M–N.
- [ ] Sự kiện nào kích hoạt invalidation (sửa JD, CV cập nhật…).

**Chính sách tuyển dụng**

- [ ] Recruiter được ghi đè ra sao?
- [ ] Ứng viên có được yêu cầu người duyệt thay cho AI (opt-out) không?

---

## 8. Kế hoạch thực hiện cho agent

| Mốc | Nội dung | Điều kiện xong |
|---|---|---|
| M0 | Khung repo, `manifest.json` và script tính hash, schema SQLite, `llama-bench` Vulkan/HIP | `pytest` xanh; manifest sinh tự động |
| M1 | Bộ sinh dữ liệu lớp S (5k → 400k) và lớp T (3–5k PDF/DOCX), ground truth, nhãn liên quan | Tạo lại từ seed cho ra đúng cùng hash dữ liệu |
| M2 | Parse, trích xuất, validate, chuẩn hóa; golden set; bake-off model | Có kết quả §5.1, §5.2, §5.9 |
| M3 | Phễu T0–T2, heuristic, `match_topk`, N–1, M–N | Có kết quả §5.3, §5.5, §5.6 |
| M4 | Search API, k6 open-loop | Có kết quả §5.4, §5.7 |
| M5 | BPMN simulator, 3 process, recruiter mock | Chạy end-to-end cả 3 process; job lỗi vào dead-letter đúng |
| M6 | Bias test, `build_design_draft.py` | Có §5.8; `DESIGN_DRAFT.md` sinh ra đầy đủ |

---

## 9. Rủi ro và giả định chưa kiểm chứng

- Các số 400k CV, 200 CV/ngày, 2.000 CV/tháng là **nghe từ khách, chưa xác nhận**.
- Hỗ trợ HIP/ROCm cho RDNA4 trên Windows, và hiệu năng Vulkan của llama.cpp trên RX 9060 XT: **phải đo**.
- Mức hỗ trợ của llama.cpp với kiến trúc Qwen3.5 (hybrid) và prefix cache trên kiến trúc này: **phải kiểm tra**.
- llama.cpp không có chế độ batch-invariant. Chế độ `throughput` có thể cho output khác nhau giữa các lần chạy; đây là hành vi đã biết.
- Kết quả "Qwen3-0.6B fine-tune vượt Qwen3-4B zero-shot" (arXiv 2510.09722) là **preprint**. Fine-tune để giai đoạn 2.
- Số hiệu điều khoản của Luật 91/2025, Nghị định 356/2025 và Luật AI 134/2025 lấy từ bình luận của các công ty luật. Cần **đối chiếu văn bản chính thức** trước khi đưa vào tài liệu cho khách.
- Đường dẫn REST External Worker của Flowable mới xác nhận qua nguồn thứ cấp.
- Dữ liệu tổng hợp có thể "sạch" hơn CV thật. Cần một tập CV thật đã ẩn danh ở giai đoạn sau để đo lệch phân phối; việc này nằm ngoài PoC.

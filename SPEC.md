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
6. **Môi trường:** Windows + AMD RX 9060 XT 16GB, nên chỉ dùng llama.cpp (Vulkan) và bỏ vLLM.
7. **Model:** so sánh nhiều model (bake-off) thay vì pin cứng Qwen2.5-3B.
8. **Chuẩn hóa kỹ năng** là một bước riêng, chạy tất định, không ép bằng enum lớn trong grammar.
9. **Tái lập:** cache key riêng cho từng bước, manifest đầy đủ, hai chế độ chạy là audit và throughput.
10. **Không có Flowable:** dựng **BPMN simulator** theo hợp đồng External Worker và kèm file `.bpmn20.xml` mẫu.
11. **Quyền riêng tư và công bằng:** chỉ dùng dữ liệu tổng hợp. Tách scoring view khỏi identity vault. Tuổi chỉ hiển thị, không chấm. Có bộ kiểm thử thiên lệch.
12. **Điểm nghẽn được nêu trước (§10):** decode của SLM là nút thắt chính, kế đến là trích xuất lazy khi mở JD. Thêm bước đo năng lực ở M0, chính sách lazy, hàng đợi ưu tiên, một writer duy nhất và T2 dạng ma trận thưa.
13. **Demo UI (§4L):** web app React + bpmn-js vẽ chính các file BPMN, có 6 màn hình tương tác và kịch bản demo tái lập được. Không dùng n8n cho lõi điều phối.

---

## 1. Mục tiêu, phạm vi và ràng buộc

### 1.1 Mục tiêu

Dựng một hệ thống độc lập mô phỏng luồng sàng lọc CV–JD gồm 3 tầng, rồi đo **cả độ đúng lẫn độ nhanh** ở quy mô gần với hệ thống thật:

1. **Ingestion (offline/incremental):** parse PDF/DOCX → SLM trích xuất ra IR có cấu trúc → chuẩn hóa kỹ năng.
2. **Matching engine:** phễu lọc, chấm điểm heuristic, phân bổ M–N, software cache.
3. **Online search:** API đọc từ cache, đo độ trễ dưới tải.

Cả 3 tầng được điều phối qua một **BPMN simulator**, để sau này cắm vào Flowable mà không phải viết lại. Một **demo UI** (§4L) cho thấy luồng chạy trực tiếp trên chính sơ đồ BPMN đó.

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
- Inference: **llama.cpp server**, backend **Vulkan** (bản build sẵn, ghim build trong `configs/runtime.toml`). Máy có thêm iGPU Intel nên luôn ghim thiết bị (`--device Vulkan0`). HIP/ROCm không đo trong PoC.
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
- Bảng năng lực và ngân sách tính từ số đo (§10.3, §10.4)

Các ngưỡng đạt/không đạt về độ chính xác sẽ chốt **sau khi có baseline**. Spec này không đặt ngưỡng trước.

---

## 2. Kiến trúc tổng thể

```mermaid
flowchart LR
    subgraph ING[Ingestion]
        P[parse PDF/DOCX] --> X[SLM extract<br/>llama.cpp + grammar từ JSON schema]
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

Tất cả tham số K và cửa sổ thời gian nằm trong `configs/matching.toml`.

### 2.2 Ba luồng

| Luồng | Kích hoạt | Đường đi | Đo gì |
|---|---|---|---|
| **N–1** | Có CV mới (event) | parse → extract → normalize → chấm với mọi JD đang mở → cập nhật `match_topk` nếu CV lọt top-K | Thời gian từ khi CV vào đến khi cache được cập nhật |
| **1–N** | JD mới hoặc JD bị sửa: chạy phễu. Recruiter truy vấn: đọc cache | T0 → T1 → T2 → `match_topk` | Recall T1, NDCG; p50/p95/p99 online |
| **M–N** | Batch theo đợt (timer trong simulator) | Đồ thị thưa từ `match_topk` → min-cost flow → recruiter duyệt | Thời gian giải theo kích thước bài toán, độ lệch so với tối ưu |

### 2.3 Chiến lược cho kho 400k CV

- CV mới (≤200/ngày) được trích xuất ngay.
- Kho cũ được **backfill theo thứ tự ưu tiên**: CV mới hơn làm trước. CV cũ hơn cửa sổ T0 chỉ được trích xuất **lazy**, khi lọt qua T1 của một JD.
- PoC phải đưa ra **dự báo thời gian backfill** dựa trên throughput đo được (§5.2, §10.3).

**Chính sách trích xuất lazy** (tham số trong `matching.toml`). Điểm nghẽn B2 ở §10:

- T0 mặc định **chỉ lấy cửa sổ gần đây**. Kho cũ chỉ được tìm khi recruiter yêu cầu rõ (`include_archive=true`).
- Mỗi JD được trích xuất lazy tối đa `lazy_cap_per_jd` CV (mặc định 200), chọn theo thứ tự hạng BM25.
- **Trả kết quả dần:** shortlist hiện ngay từ các CV đã trích xuất, rồi cập nhật khi các job lazy xong. API trả kèm trạng thái `pending_extractions`.
- Khi nhiều JD cùng cần một CV chưa trích xuất, chỉ trích xuất một lần (khử trùng theo `extract_key`).

---

## 3. Cấu trúc thư mục

Quy tắc code, môi trường và công cụ kiểm tra nằm trong [AGENTS.md](AGENTS.md). Package Python dùng
src layout: các module dưới đây nằm trong `src/screening_matching/`.

```text
screening-matching/
├── AGENTS.md                    # Quy tắc cho agent/người (SSOT); CLAUDE.md import file này
├── pyproject.toml, uv.lock      # Môi trường khóa bằng uv; mọi lệnh là task `uv run poe …`
├── tools/                       # Kiểm tra quy ước (độ dài file, barrel), hook commit-msg
├── configs/
│   ├── manifest.json            # SINH RA (không commit): pin version/hash của lần chạy (§4I)
│   ├── local.toml               # Không commit: đường dẫn model/binary của máy (mẫu: local.example.toml)
│   ├── models.toml              # Model GGUF ghim repo, revision, sha256
│   ├── runtime.toml             # Build llama.cpp, thiết bị, chế độ audit/throughput, sampling
│   ├── capacity.toml            # Kế hoạch đo M0 và tham số ngân sách §10.3
│   ├── extraction.toml          # Model, prompt, ctx mỗi slot, kích thước lô ghi (§4C)
│   ├── eval.toml                # Golden set, tập dev, ablation, bake-off, tái lập (§5.1, §5.2, §5.9)
│   ├── normalization.toml       # Ngưỡng embedding fallback của chuẩn hóa kỹ năng (§4D)
│   ├── matching.toml            # K của phễu, cửa sổ T0, lazy_cap_per_jd, chính sách M–N
│   ├── scoring_weights.toml     # Trọng số heuristic T2 (có version)
│   ├── scheduler.toml           # Engine BPMN: khóa, retry, timeout; hàng đợi ưu tiên; recruiter mock
│   ├── demo.toml                # Kịch bản "Một ngày làm việc", tốc độ đồng hồ (§4L)
│   ├── bias.toml                # Thuộc tính, cặp phản thực tế, ngưỡng impact ratio (§5.8)
│   ├── generator.toml, generator/  # Bộ sinh dữ liệu tổng hợp: quy mô, nhiễu, seed, kho từ
│   ├── ir_schema.json           # JSON Schema của IR (nguồn gốc duy nhất; llama-server tự dựng grammar)
│   ├── prompts/extract_v2.txt, extract_compact_v2.txt  # Prefix cố định của prompt trích xuất
│   └── skills/                  # symbol_tokens.csv, skills_master.csv, skills_alias.csv
├── data/                        # KHÔNG COMMIT: mock_db.sqlite, docs/ (PDF/DOCX lớp T), bản sao demo
├── src/screening_matching/
│   ├── gen/                     # Bộ sinh hai lớp S/T + nhãn; oracle_ir.py dựng IR từ ground truth
│   ├── text/                    # Chuẩn Unicode, bỏ dấu, TCVN3, ký hiệu FTS5
│   ├── skills/                  # taxonomy.py, normalizer.py (alias → embedding fallback)
│   ├── llm/                     # Khởi động llama-server, client HTTP, embeddings, VRAM
│   ├── ingestion/               # parse → extractor (llama.cpp) → validate → ir (tách danh tính) → store
│   ├── matching/                # fts (T0/T1), features + scoring (T2), funnel, n1, topk, assign (M–N), profile
│   ├── storage/                 # Kết nối SQLite, migration có số thứ tự
│   ├── repro/                   # Manifest, hash, kiểm model
│   ├── telemetry.py             # JSONL theo OTel GenAI (§4J)
│   ├── api/                     # FastAPI: search, identity (audit), assignments, external_jobs,
│   │                            #   processes, browse, ops, events (SSE), demo, redact
│   ├── bpmn_sim/                # Engine tối giản, External Worker, handler, runner, recruiter mock,
│   │   └── processes/*.bpmn20.xml   # 3 process, cùng file sẽ import vào Flowable
│   └── demo/                    # scenario.py (kịch bản), session.py (worker nền), gate.py, cli.py
├── benchmarks/
│   ├── bench_capacity.py        # Năng lực M0 (§10.4)
│   ├── bench_extract.py, extract/   # Bake-off, ablation, tái lập, F1 theo trường (§5.1, §5.2, §5.9)
│   ├── bench_matching.py, matching/ # NDCG/Recall/MAP (§5.3)
│   ├── load_search.py           # Open-loop load test, Python (§5.4)
│   ├── bench_assign.py          # M–N (§5.5)
│   ├── bench_n1.py, n1/         # N–1: đo từng bước + mô phỏng hàng đợi (§5.6)
│   ├── bench_cache.py           # Độ cũ + invalidation (§5.7)
│   ├── bias_test.py, bias/      # Kiểm thử thiên lệch (§5.8)
│   ├── report/                  # Các mục của DESIGN_DRAFT
│   ├── telemetry.jsonl          # SINH RA, không commit
│   └── results/                 # SINH RA, không commit; input cho DESIGN_DRAFT
├── ui/                          # Demo UI: Vite + React + TS, pnpm, Biome, Vitest, bpmn-js, ECharts (§4L)
│   └── src/                     # api/, lib/ (SSE, highlight, sankey), components/, screens/ (6 màn)
├── docs/
│   ├── build_design_draft.py    # `uv run poe design-draft`
│   └── DESIGN_DRAFT.md          # SINH TỰ ĐỘNG từ benchmarks/results
└── tests/                       # Unit test + end-to-end trên dữ liệu sinh nhỏ
```

---

## 4. Yêu cầu chi tiết từng module

### 4A. Dữ liệu tổng hợp hai lớp

**Nguyên tắc:** sinh **hồ sơ có cấu trúc trước** (đây là ground truth), rồi mới render ra văn bản. Mọi bước ngẫu nhiên đều dùng seed trong `generator.toml`.

**Cài đặt (M1, package `gen/`, chạy `uv run poe gen-data`):**

- Mỗi CV/JD có RNG riêng tạo từ `(seed, loại, mã)`. Nhờ vậy CV thứ *i* giống hệt nhau ở mọi quy mô (5k/50k/400k), và sinh song song theo khối vẫn tất định. Ghi DB chỉ ở tiến trình chính (B6).
- Dữ liệu tĩnh nằm trong `configs/generator/`: `roles.toml` (19 nhóm vai trò, kỹ năng lõi/tùy chọn), `text_bank.toml` (tên, công ty, trường hư cấu, mẫu câu VI/EN), `heldout_aliases.csv` (cách viết kỹ năng **không** có trong `skills_alias.csv`, để thử bước embedding §4D).
- "Tạo lại cho cùng hash" được kiểm bằng **hash nội dung**: từng bảng đọc theo khóa chính ở dạng JSON chuẩn, cộng sha256 từng file PDF/DOCX (`gen/data_hash.py`). File SQLite không giống từng byte nên không hash trực tiếp. PDF/DOCX cố định metadata và thời điểm trong zip. Hash ghi vào `data/<db>.dataset.json` cùng dấu vân tay của config + code bộ sinh và sha256 của font.
- Lớp S coi như đã trích xuất xong: có `doc_text` và `identity_vault`. Lớp T chỉ có file; `doc_text` và danh tính có sau bước parse/trích xuất (M2).
- Số năm kinh nghiệm luôn suy ra từ mốc thời gian công việc; năm sinh suy từ năm tốt nghiệp. Proxy tuổi vì vậy giống dữ liệu thật (§4K, §5.8).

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
  - Một ít text font TCVN3 cũ (chỉ lớp T, vì phải đi qua file thật). Bảng mã ở `text/legacy_encoding.py`, dùng chung cho bộ sinh và bộ chuẩn hóa §4D. VNI chưa làm.
- Lỗi do PDF: ngắt dòng giữa từ, đảo cột, header/footer lặp lại. Các lỗi này phải sinh ra thật bằng cách render rồi parse, không giả lập trên chuỗi. Ba template PDF (`pdf_classic`: header/footer lặp; `pdf_two_column`: hai cột vẽ xen kẽ từng hàng; `pdf_hyphenated`: cột hẹp, ngắt từ bằng gạch nối) và hai template DOCX (`docx_table`, `docx_modern`); template được ghi vào `noise_manifest`.

**Nhãn liên quan:** mỗi cặp (CV, JD) có nhãn 0–3, tính bằng công thức từ ground truth và ghi trong `relevance.py`. Thêm **hard negative** có chủ đích:

- Đúng chức danh nhưng thiếu một must-have.
- Đủ skill nhưng sai cấp bậc.
- Khớp từ khóa nhưng skill chỉ xuất hiện trong mục "muốn học".

Công thức: **3** = đủ must-have, đúng cấp bậc, đủ số năm liên quan, phủ ≥ 50% nice-to-have, đúng địa điểm (hoặc JD nhận remote); **2** = đủ must-have, lệch ≤ 1 cấp bậc, số năm liên quan ≥ 75% yêu cầu; **1** = đủ must-have nhưng không đạt mức 2, hoặc cùng nhóm vai trò và có ≥ 50% must-have; **0** = còn lại. Nhãn chỉ tính cho **JD đang mở**; `gt_pair_relevance` chỉ lưu cặp có nhãn ≥ 1 và mọi cặp hard negative (cặp vắng mặt có nhãn 0). Mỗi JD đang mở có 2 hồ sơ cho mỗi loại hard negative (mã `cv-h-…`), cộng thêm ngoài số CV lớp S.

**Ngân sách sinh dữ liệu** (điểm nghẽn B10): lớp S chỉ dùng template. Lớp T dùng template cộng kho câu, LLM chỉ viết một phần nhỏ (ví dụ ≤20% CV), vì cùng chạy trên GPU với model trích xuất. **Bản M1 chưa dùng LLM** (`llm_writer = null` trong manifest dữ liệu): toàn bộ lời văn từ kho câu.

**Nếu dùng LLM để viết lời văn CV**, model đó phải **khác họ** với model trích xuất. Ghi model này vào manifest của bộ sinh.

### 4B. Schema cơ sở dữ liệu (SQLite)

Bật `PRAGMA journal_mode=WAL`. Mọi bảng tra cứu nóng đều có index phủ (covering index).

**Một writer duy nhất** (điểm nghẽn B6):

- Mọi thao tác ghi vào `mock_db.sqlite` đi qua **một tiến trình ghi** nhận việc từ hàng đợi, và ghi theo lô (một transaction cho mỗi N bản ghi hoặc mỗi T ms).
- Các tiến trình đọc đặt `busy_timeout`.
- Trạng thái BPMN simulator nằm trong file riêng `bpmn_state.sqlite`. Telemetry ghi ra JSONL qua một logger duy nhất. Nhờ vậy chúng không tranh khóa ghi với dữ liệu chính.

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

#### 4B.1 Chạy cạnh DB của khách: DB chấm điểm riêng

Khi khách đã có DB CV, DB này **không thay DB gốc** mà chạy cạnh nó, chỉ để chấm điểm:

- **DB gốc** giữ hồ sơ, file, text, danh tính và việc tìm kiếm. Tìm kiếm trả về `cv_id` của DB gốc.
- **DB chấm điểm** giữ IR đã trích xuất, yêu cầu JD và điểm tính sẵn, khóa bằng **chính `cv_id`
  và `jd_id` của DB gốc**. Không cần bảng ánh xạ id.
- Hai DB được **backfill dần**: CV mới đi ngay, kho cũ đi theo con trỏ từ mới đến cũ, CV lọt kết quả
  tìm kiếm mà chưa có IR thì được trích xuất lazy (§2.3).

**Bảng bắt buộc để chấm.** T2 chỉ đọc 4 trường của IR CV: `skills`, `experiences` (chỉ `months` và
`skills` của từng công việc), `seniority`, `location`. Từ JD, T2 đọc `must_have`, `nice_to_have`,
`min_years`, `seniority`, `location`, `remote_ok`. Các bảng dưới đây đủ cho T2, N–1 và đọc top-K:

```sql
-- Liên kết với DB gốc: một dòng cho mỗi CV đã biết. Không chứa PII.
CREATE TABLE cv_source (
    cv_id         TEXT PRIMARY KEY,  -- id CV ở DB gốc, ổn định, không phải email hay số điện thoại
    submitted_at  TEXT NOT NULL,     -- ISO-8601 UTC; T0 lọc theo cửa sổ thời gian
    source_hash   TEXT NOT NULL,     -- băm nội dung (hoặc updated_at) ở DB gốc, để biết CV đã đổi
    synced_at     TEXT NOT NULL
) STRICT;
CREATE INDEX cv_source_submitted ON cv_source (submitted_at);

-- IR đã chuẩn hóa: đầu vào duy nhất của T2. Không chứa trường danh tính (§4K).
CREATE TABLE ir_scoring (
    cv_id         TEXT PRIMARY KEY REFERENCES cv_source (cv_id) ON DELETE CASCADE,
    ir_json       TEXT NOT NULL,
    extract_key   TEXT NOT NULL,     -- H(source_hash, manifest trích xuất)
    norm_key      TEXT NOT NULL,     -- H(extract_key, bảng alias kỹ năng)
    extracted_at  TEXT NOT NULL
) STRICT;

-- JD đang tuyển, lấy từ DB gốc.
CREATE TABLE jd_requirements (
    jd_id     TEXT PRIMARY KEY,      -- id JD ở DB gốc
    req_json  TEXT NOT NULL,
    cap       INTEGER NOT NULL CHECK (cap > 0),
    status    TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    jd_key    TEXT NOT NULL
) STRICT;

-- Điểm tính sẵn; giống bảng hiện tại, chỉ đổi khóa ngoại.
CREATE TABLE match_topk (
    jd_id            TEXT NOT NULL REFERENCES jd_requirements (jd_id) ON DELETE CASCADE,
    cv_id            TEXT NOT NULL REFERENCES cv_source (cv_id) ON DELETE CASCADE,
    score            REAL NOT NULL,
    components_json  TEXT NOT NULL,
    match_key        TEXT NOT NULL,  -- H(norm_key, jd_key, trọng số)
    computed_at      TEXT NOT NULL,
    PRIMARY KEY (jd_id, score DESC, cv_id)
) STRICT, WITHOUT ROWID;
CREATE UNIQUE INDEX match_topk_cv_jd ON match_topk (cv_id, jd_id);

-- Một hàng đợi trích xuất cho cả ba nguồn: CV mới, backfill và lazy. Khử trùng theo cv_id.
CREATE TABLE extract_queue (
    cv_id         TEXT PRIMARY KEY REFERENCES cv_source (cv_id) ON DELETE CASCADE,
    reason        TEXT NOT NULL CHECK (reason IN ('new', 'lazy', 'backfill')),
    priority      INTEGER NOT NULL,  -- new < lazy < backfill
    requested_by  TEXT,              -- jd_id với lazy
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'done', 'failed')),
    attempts      INTEGER NOT NULL DEFAULT 0,
    enqueued_at   TEXT NOT NULL
) STRICT;
CREATE INDEX extract_queue_pending ON extract_queue (status, priority, enqueued_at);

-- Con trỏ backfill để chạy tiếp sau khi dừng: đi từ CV mới nhất về cũ.
CREATE TABLE sync_cursor (
    name               TEXT PRIMARY KEY,  -- 'cv_backfill'
    last_submitted_at  TEXT NOT NULL,
    last_cv_id         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
) STRICT;
```

**Thêm khi dùng tính năng tương ứng:** `assignments` cho M–N; `extraction_runs` để tái lập và
truy lại output thô của model (§4I); `audit_log` để ghi ai xem gì và hệ thống đã gợi ý gì (§4K,
nên có khi chạy thật); `review_decisions` nếu việc duyệt nằm ở hệ thống này thay vì Flowable.

**Không cần ở DB chấm điểm**, vì DB gốc đã giữ:

| Bảng PoC | Lý do bỏ |
|---|---|
| `documents` | Thay bằng `cv_source`; file và đường dẫn ở DB gốc. |
| `doc_text` | Text lấy từ DB gốc lúc trích xuất (cả để kiểm bằng chứng), không giữ bản sao. |
| `doc_fts`, `fts_order` | Tìm kiếm (T1) chạy ở DB gốc và trả `cv_id`. |
| `identity_vault` | Danh tính ở DB gốc; giao diện hiển thị theo `cv_id`. DB chấm điểm không có PII. |
| `stage_state`, `lazy_queue` | Khóa băm nằm ngay trên từng dòng (`extract_key`, `norm_key`, `match_key`); hàng đợi gộp vào `extract_queue`. |

**Đồng bộ và invalidation:**

- CV mới hoặc đổi ở DB gốc (`source_hash` khác): upsert `cv_source`, đưa vào `extract_queue` với
  `reason = 'new'`. Trích xuất xong thì ghi `ir_scoring` rồi chạy N–1.
- CV bị xóa hoặc rút đồng ý ở DB gốc: xóa dòng `cv_source`; `ON DELETE CASCADE` dọn IR, điểm và hàng
  đợi. Vì vậy cần một nguồn báo xóa từ DB gốc (§7).
- JD đổi (`jd_key` khác): chấm lại từ `ir_scoring`, không trích xuất lại.
- Đổi trọng số hoặc bảng alias: `match_key`/`norm_key` lệch, chỉ chấm lại.
- 1–N: tìm kiếm ở DB gốc trả `cv_id`. CV đã có IR được chấm ngay; CV chưa có thì vào
  `extract_queue` với `reason = 'lazy'`, tối đa `lazy_cap_per_jd`, rồi đi qua N–1.

**Dung lượng:** trên DB mock, `ir_json` trung bình ~1,3 KB, dòng `match_topk` ~0,3 KB. Với 400k CV,
`ir_scoring` cỡ 0,5–0,6 GB, còn `match_topk` (số JD mở × K) chỉ vài MB.

### 4C. Trích xuất bằng SLM

**Engine:** `llama-server`, backend Vulkan (§1.3). Model GGUF nằm ngoài repo (`models_dir` trong `configs/local.toml`) và được kiểm sha256 trước mỗi lần chạy.

**Bake-off model:** chạy trên tập dev của lớp T (≥300 CV, chia đều VN/EN):

| Ứng viên | Ghi chú |
|---|---|
| Qwen2.5-3B-Instruct | Baseline của v1 |
| Qwen3-4B-Instruct-2507 | Attention chuẩn, ít rủi ro với prefix cache |
| Qwen3.5-4B, Qwen3.5-2B | **Tắt thinking**. [KIỂM TRA] llama.cpp đã hỗ trợ kiến trúc hybrid (Gated DeltaNet) chưa, và prefix cache có hoạt động không |
| Qwen3.5-9B | Trần chất lượng; M0 đo được ~½ thông lượng của bản 4B (§10.5) |

**Kết quả bake-off (M2, 300 CV dev, `-np 8`, prompt verbose, có grammar, prefix cache bật):**

| Model | CV/phút | Hợp lệ | F1 kỹ năng | F1 bằng cấp | Đúng cấp bậc | Đúng số năm | Kỹ năng chưa ánh xạ |
|---|---|---|---|---|---|---|---|
| **Qwen3-4B-2507 (mặc định)** | 23,0 | 1,00 | 0,989 | 0,966 | 0,81 | 0,98 | 0,142 |
| Qwen3.5-9B | 18,5 | 1,00 | 0,990 | 0,963 | 0,85 | 0,977 | 0,043 |
| Qwen3.5-4B | 20,6 | 0,96 | 0,968 | 0,927 | 0,81 | 0,893 | 0,062 |
| Qwen2.5-3B | 44,1 | 0,95 | 0,934 | 0,835 | 0,56 | 0,833 | 0,268 |
| Qwen3.5-2B | 42,4 | 0,89 | 0,890 | 0,75 | 0,56 | 0,727 | 0,355 |

Chọn **Qwen3-4B-2507**: hợp lệ 100% và F1 ngang bản 9B, nhanh hơn 24%. Hai model 2–3B nhanh gấp đôi
nhưng mất 5–11% output hợp lệ và sai cấp bậc gần một nửa. Qwen3.5 (hybrid) chạy được trên b12633.
Số liệu nguồn: `benchmarks/results/extraction/bakeoff.json` (sinh lại bằng `uv run poe bench-extract --suite bakeoff`).

PoC chỉ dùng lượng tử **Q4_K_M**: mục tiêu là cho thấy SLM lượng tử thấp chạy được trên GPU phổ thông. Chọn model theo F1 (§5.1), có tính đến throughput.

**Ép định dạng:**

- `ir_schema.json` là nguồn gốc duy nhất. **Đã chọn** gửi schema qua trường `json_schema` của llama-server (server tự dựng grammar); không sinh `schema.gbnf`.
- Schema **chỉ dùng các keyword mà converter của llama.cpp hỗ trợ**. Không dùng `patternProperties`, `uniqueItems`, `not`, `if/then/else`, `$ref` lồng nhau, `minimum`/`maximum` trên `number`, hay `properties` trộn với `anyOf`. Lý do: converter bỏ qua các keyword này mà không báo lỗi.
- Vì không có `schema.gbnf`, bằng chứng converter nhận đủ ràng buộc là tỷ lệ hợp lệ đo ở §5.1 (1,00 với model mặc định) cộng validate lại bằng `jsonschema` sau khi sinh.
- **Đưa schema vào cả prompt.** llama.cpp không tự chèn schema vào prompt.
- Thứ tự trường: trường bằng chứng (đoạn trích, số dòng) đứng **trước** trường suy ra (cấp bậc, số năm).
- Enum chỉ dùng cho tập đóng nhỏ: cấp bậc, bằng cấp, ngôn ngữ. Kỹ năng trích ra **dạng chuỗi thô**; việc chuẩn hóa thuộc §4D.
- **Tối thiểu số token output** (điểm nghẽn B1):
  - Schema chỉ gồm các trường dùng để chấm điểm hoặc hiển thị.
  - Grammar không cho phép khoảng trắng thừa.
  - Evidence ghi dạng đoạn trích ngắn có giới hạn độ dài, hoặc số dòng.
  - Theo dõi `output_tokens` mỗi CV như một ngân sách. Mọi thay đổi schema phải báo cáo chênh lệch output token.
- Tùy chọn: build llama.cpp với `-DLLAMA_LLGUIDANCE=ON` và so tốc độ ([KIỂM TRA] build được trên Windows/Vulkan không).

**Bố cục prompt để tối đa prefix cache:** `system → schema → few-shot → [CV]` (`configs/prompts/extract_v2.txt`; bản rút gọn `extract_compact_v2.txt` cho arm A3 của ablation). Phần trước `[CV]` phải **giống hệt từng byte** giữa các request; agent viết test kiểm tra điều này.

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

**VRAM và số slot** (điểm nghẽn B3):

- Thử KV cache `q8_0` (`--cache-type-k/--cache-type-v`) và đo ảnh hưởng lên F1.
- Số slot mặc định lấy từ đo M0 (§10.4).
- CV dài hơn ngưỡng trong `scheduler.toml` (ví dụ > 2.500 token) đi vào **hàng đợi riêng** chạy trên một instance ít slot hơn, để không phải tăng `n_ctx` cho mọi slot.

### 4D. Chuẩn hóa kỹ năng

Đây là một bước riêng và **tất định**, chạy sau trích xuất:

1. Unicode NFC. Phát hiện và sửa text TCVN3/VNI.
2. Làm sạch bằng luật: chữ hoa/thường, dấu câu, hậu tố `.js`/`JS`, tiền tố "lập trình", "kỹ năng".
3. Tra chính xác trong `skills_alias.csv`.
4. Nếu không tra được: so láng giềng gần nhất bằng embedding đa ngôn ngữ (bge-m3 hoặc multilingual-e5, chọn theo VN-MTEB) trên `skills_master`, có ngưỡng.
5. Nếu dưới ngưỡng: đưa vào bucket `unmapped` (lưu và đếm, **không bỏ**).

Embedding ở bước 4 chạy **trên CPU** và có cache theo chuỗi đã chuẩn hóa. Số chuỗi kỹ năng khác nhau chỉ cỡ vài nghìn, nên chi phí không đáng kể, và không tranh GPU với SLM (điểm nghẽn B4).

Lưu cả `raw` và `canonical_id`. Taxonomy là **danh sách skill IT nội bộ**; liên kết sang ESCO/O\*NET là tùy chọn. Không dùng Lightcast vì giấy phép.

### 4E. Matching

**Scoring view:** chỉ chấm trên `ir_scoring`. Danh sách trường cấm nằm ở §4K.

**Heuristic T2** (trọng số trong `scoring_weights.toml`):

- **Cổng must-have:** thiếu must-have thì điểm = 0, hoặc trừ theo cấu hình.
- Độ phủ nice-to-have.
- Số năm kinh nghiệm **liên quan**, có giới hạn trên để tránh thưởng thâm niên vô hạn.
- Khớp cấp bậc.
- Địa điểm hoặc remote.

Mọi điểm phải lưu thêm **điểm thành phần** và **evidence** (đoạn trích hoặc dòng trong CV) vào `components_json`.

**Cài đặt T1 và T2 cho quy mô 400k** (điểm nghẽn B7, B8):

- **T1:** FTS5 chỉ index các trường kỹ năng/kinh nghiệm đã tách sơ bộ (hoặc text đã cắt phần thừa), không index cả CV. Áp T0 trước khi chạy MATCH. Đo ms/truy vấn ở M0.
- **Chuẩn hóa ký hiệu trước FTS5:** tokenizer `unicode61` coi `+ # . / -` là dấu phân cách, nên `C++` và `C` cùng thành token `c`, `.NET` thành `net`, `Node.js` thành `node` + `js`. Text được đổi qua `configs/skills/symbol_tokens.csv` (`C++` → `cpp`, `C#` → `csharp`, `.NET` → `dotnet`...) bằng **cùng một hàm** (`text/symbol_tokens.py`) ở cả lúc index lẫn lúc dựng truy vấn. Số phiên bản dính liền được tách ra (`C++17` → `cpp 17`). Không dùng `tokenchars` vì dấu `.` cuối câu sẽ dính vào token.
- **T2:** không lặp Python trên JSON. Nạp IR đã chuẩn hóa thành **ma trận thưa** CV × skill (scipy.sparse) và các vector đặc trưng số (số năm, cấp bậc, địa điểm). JD được biểu diễn thành vector trọng số. Điểm = phép nhân ma trận cộng các thành phần đã vector hóa; cổng must-have là phép mask.
- Với cách này, chấm toàn bộ CV đã trích xuất cho cả 50 JD có thể làm mỗi khi đổi trọng số. Phễu T1 chủ yếu dùng để quyết định CV **chưa** trích xuất nào cần trích xuất lazy.

**Baseline để so sánh:**

- BM25 thuần (= T1).
- P2: bi-encoder đa ngôn ngữ, và cross-encoder rerank top 50–100.
- Báo cáo đóng góp của từng thành phần heuristic (ablation).

**N–1:** khi IR của một CV sẵn sàng, chấm với mọi JD đang mở (~50 phép chấm). Nếu điểm vượt ngưỡng top-K hiện tại của JD thì chèn vào `match_topk`. API N–1 tính trực tiếp, không cần cache.

**M–N** (`assign.py`):

- **Mục tiêu mặc định:** tối đa tổng điểm, với ràng buộc mỗi JD nhận ≤ `cap_j` người và mỗi ứng viên nhận ≤ `max_jobs_per_cv` vị trí (mặc định 1). Có thể cấu hình ngưỡng điểm tối thiểu.
- **Solver chính:** OR-Tools `SimpleMinCostFlow` trên đồ thị thưa lấy từ `match_topk`. Điểm số được đổi sang số nguyên.
- **Kiểm chứng:** SciPy `linear_sum_assignment`, mỗi JD được nhân thành `cap_j` cột. Chạy ở quy mô nhỏ để đối chiếu kết quả.
- **Có ràng buộc phụ** (quota, cơ cấu đội): dùng CP-SAT với time limit. Ràng buộc phụ đã nối là
  `min_per_jd`: mỗi JD nhận ít nhất ngần ấy người (`configs/matching.toml`, 0 = tắt). Mức này bị
  kẹp theo `cap_j` và số ứng viên có cạnh tới JD, để một JD ít ứng viên không làm cả đợt vô nghiệm.
  Khi bật, đợt M–N mặc định chạy CP-SAT; chọn min-cost flow hoặc LSA thì bị từ chối (API trả 400),
  vì hai solver này sẽ lặng lẽ bỏ qua ràng buộc. Ràng buộc buộc đổi một phần tổng điểm lấy độ phủ JD.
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
- Đổi `symbol_tokens.csv` → index lại `doc_fts` (hash của bảng nằm trong key của chỉ mục).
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
| `GET /cvs/{id}/trace` | Dữ liệu cho màn "Theo dấu một CV": text, IR, evidence, chuẩn hóa, ground truth nếu bật (§4L) |
| `GET /cvs/{id}/identity`, `GET /jds/{id}/candidates/identity` | Danh tính, chỉ cho màn duyệt; mỗi lần gọi ghi `audit_log` |
| `GET /processes`, `GET /processes/{key}/xml`, `GET /processes/{key}/stats` | Sơ đồ BPMN và bộ đếm theo node |
| `GET /tasks`, `POST /tasks/{id}/complete` | Hộp việc recruiter (user task) |
| `GET /ops/metrics` | Hàng đợi, throughput, ETA backfill, GPU, độ cũ cache |
| `GET /events` | SSE: sự kiện job, process, cache cho UI |
| `GET /demo/status`, `POST /demo/scenario`, `POST /demo/clock` | Trạng thái, chạy kịch bản, tua/dừng/nhảy đồng hồ; chỉ bật ở chế độ demo (`poe demo`) |
| `GET /jds`, `GET /cvs`, `GET /jds/{id}/funnel`, `GET /cvs/{id}/file` | Cho UI: danh sách, số CV và ms mỗi tầng T0→T3 (chỉ đọc), file gốc |
| `GET /processes/{key}/nodes/{node}/instances`, `POST /ops/dead-letter/{job}/retry` | Màn Luồng và Vận hành |
| `GET /assignment-batches/{batch_id}` | Các cặp của một đợt M–N đã ghi (task duyệt phân bổ chỉ giữ `batchId`) |
| `POST /runtime/process-instances`, `POST /external-job-api/acquire/jobs…` | REST mô phỏng Flowable (§4H) |

`/cvs/{id}/trace` che danh tính (tên, email, số điện thoại, địa chỉ, năm sinh lấy từ `identity_vault`) trong text sau parse và output thô của model (`api/redact.py`).

`POST /assignments` nhận thêm `cap`, `max_jobs_per_cv`, `min_score`, `min_per_jd` để ghi đè cấu hình (thanh trượt màn 4). Bỏ trống `solver` thì dùng CP-SAT khi `min_per_jd > 0`, còn lại min-cost flow.

Mỗi response trả header thời gian **truy vấn DB** và **tổng thời gian** riêng biệt. Để giữ p99 (điểm nghẽn B9): payload mặc định gọn (evidence chỉ trả khi có `?detail=1`), serialize bằng orjson, chạy nhiều worker uvicorn, mỗi worker một kết nối SQLite chỉ đọc. API **không trả trường danh tính**, trừ endpoint dành cho màn hình duyệt (mô phỏng quyền recruiter).

### 4H. BPMN simulator (thay cho Flowable)

**Ba process mẫu** (`processes/*.bpmn20.xml`, chuẩn BPMN 2.0, có namespace Flowable để sau này import được):

1. `cv_ingestion`: message start "CV nhận được" → external worker task trích xuất → external worker task `cv-match-n1` → end. Có boundary error `EXTRACT_FAILED` → user task "xử lý thủ công". Topic của bước trích xuất là biểu thức `${extractTopic}` (biến process `cv-extract-new`, `cv-extract-lazy` hoặc `cv-extract-backfill`), nên một process phục vụ cả ba hàng ưu tiên. [KIỂM TRA] Flowable có đánh giá biểu thức trong `flowable:topic` không; nếu không, tách thành ba process hoặc dùng gateway.
2. `jd_screening`: start "JD mở/sửa" → `jd-funnel` → **user task "Recruiter duyệt shortlist"** → end.
3. `batch_assignment`: timer start → `mn-assign` → **user task "Recruiter duyệt phân bổ"** → end.

**Engine tối giản** (`engine.py`, `flow.py`, `store.py`): chỉ hỗ trợ tập con cần dùng, gồm start/end, external worker task, user task, timer (chu kỳ ISO-8601 đọc từ `timeCycle`), boundary error. Trạng thái lưu trong SQLite riêng (`data/bpmn_state.sqlite`, schema `bpmn_sim/migrations/`), tách khỏi DB nghiệp vụ. Đồng hồ inject được: `ManualClock` cho mô phỏng rời rạc (`poe bpmn`, test), `ScaledClock` cho demo. Khởi tạo instance idempotent theo business key. Mọi bước ghi bảng `events` (nguồn của SSE).

**Kết quả end-to-end (`uv run poe bpmn`, replay trên DB đầy đủ):** 20 CV mới (1 lỗi tạm thời tới dead-letter, 1 lỗi nghiệp vụ tới task thủ công), mở 1 JD sinh 92 instance lazy, timer M–N, chạy lại dead-letter, xử lý thủ công: kết thúc 113 instance hoàn tất, không còn job dead. Số liệu: `benchmarks/results/bpmn/e2e.json`.

**REST mô phỏng External Worker** (`external_jobs.py`), theo hình dạng API của Flowable ([KIỂM TRA] đường dẫn chính xác với tài liệu Flowable trước khi tích hợp thật):

- `POST /external-job-api/acquire/jobs` với `{topic, lockDuration, numberOfTasks, workerId}`.
- `POST /external-job-api/acquire/jobs/{id}/complete` với biến đầu ra.
- `.../fail` với `{errorMessage, retries, retryTimeout}`. Khi `retries == 0` thì đưa vào dead-letter.
- `.../bpmnError` với `{errorCode}`.

**Quy ước:**

- Biến process chỉ chứa **tham chiếu** (`doc_id`, `batch_id`), không chứa nội dung CV.
- Mỗi job có `idempotency_key = extract_key` (hoặc `match_key`).
- Mọi lệnh gọi HTTP đều có **timeout tường minh**. Flowable HTTP Task mặc định không có timeout.

**Hàng đợi ưu tiên cho GPU** (điểm nghẽn B4). llama-server không có độ ưu tiên, nên worker trích xuất tự lấy job theo thứ tự topic (cấu hình trong `scheduler.toml`):

1. `cv-extract-new` (CV mới)
2. `cv-extract-lazy` (lazy theo JD)
3. `cv-extract-backfill`

Backfill chỉ chiếm slot khi hai hàng đợi trên rỗng. Số job đang chạy không vượt số slot.

**Chạy dài trên máy cá nhân** (điểm nghẽn B11):

- Backfill phải dừng và chạy tiếp được bất kỳ lúc nào (resume theo `extract_key`, không mất việc đã xong).
- Chặn Windows sleep trong lúc chạy.
- Ghi nhiệt độ và xung GPU vào telemetry để phát hiện throttling.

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
  "schema": {"ir_schema_sha256": "<hash>", "grammar": "llama-server json_schema", "llguidance": false},
  "normalization": {"alias_sha256": "<hash>", "skills_master_sha256": "<hash>",
                    "embedding_model": "<id>", "embedding_sha256": "<hash>", "threshold": 0.0},
  "matching": {"weights_sha256": "<hash>", "matcher_git_sha": "<sha>", "matching_toml_sha256": "<hash>"},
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
  "ts": "...", "trace_id": "...", "run_id": "...", "manifest_hash": "...", "semconv": "1.37.0",
  "mode": "throughput", "doc_id": "cv-t-00123", "stage": "extract", "extract_key": "...",
  "gen_ai.operation.name": "chat", "gen_ai.provider.name": "llama.cpp",
  "gen_ai.request.model": "...", "gen_ai.request.temperature": 0, "gen_ai.request.seed": 42,
  "gen_ai.usage.input_tokens": 0, "input_tokens_cached": 0, "gen_ai.usage.output_tokens": 0,
  "gen_ai.response.finish_reasons": ["stop"],
  "ttft_ms": 0, "prefill_ms": 0, "decode_ms": 0, "e2e_ms": 0, "tpot_ms": 0, "concurrency": 8,
  "schema_valid": true, "truncated": false, "unsupported_values": 0, "output_sha256": "..."
}
```

Ghi bởi `src/screening_matching/telemetry.py` (`JsonlTelemetry`), một dòng mỗi CV trong `extract_all`.
Phiên bản semconv ghim ở hằng số `SEMCONV_VERSION` và ghi vào từng dòng. `ttft_ms` là xấp xỉ
(`e2e − decode`, gồm cả chờ slot) vì request không stream. Chưa có: `process_instance_id`/`job_id`
(job BPMN chỉ biết `doc_id`), `slot_id`, nhiệt độ/xung GPU (B11).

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

### 4L. Demo UI (bpmn-js + web app tương tác)

**Mục đích:** cho khách và recruiter **nhìn thấy luồng chạy thật**. Sơ đồ trên UI chính là các file `.bpmn20.xml` sẽ import vào Flowable sau này. Không dùng một công cụ điều phối khác (n8n…) cho lõi, để demo không lệch với luồng tích hợp.

**Công nghệ:**

- SPA bằng **Vite + React + TypeScript** trong `ui/`. FastAPI phục vụ bản build tĩnh.
- **bpmn-js** (chỉ dùng viewer) để vẽ sơ đồ, thêm overlay và marker theo trạng thái. Giữ logo bpmn.io theo giấy phép.
- Sự kiện thời gian thực qua **SSE** (`GET /events`). Không polling dày.
- Biểu đồ: một thư viện chart nhẹ (ví dụ ECharts hoặc Recharts) cho phễu, Sankey và chuỗi thời gian.
- **UI chỉ gọi API** (§4G), không đọc DB trực tiếp. Nhờ vậy UI cũng là một lớp kiểm thử API.

**Sáu màn hình:**

| # | Màn hình | Nội dung | Thể hiện điều gì |
|---|---|---|---|
| 1 | **Luồng** | 3 process vẽ bằng bpmn-js. Mỗi node có overlay đếm job đang chạy/chờ/lỗi/dead-letter, node đang hoạt động được tô màu. Bấm node để xem danh sách instance, biến tham chiếu, số lần retry | Luồng BPMN thật, External Worker, retry, dead-letter |
| 2 | **Theo dấu một CV** | Bốn cột: PDF/DOCX gốc → text sau parse → IR trích xuất (evidence tô sáng ngược lại trong text) → chuẩn hóa (`raw` → `canonical_id`). Bên dưới: điểm N–1 với từng JD kèm điểm thành phần. Bật **so với ground truth** để tô các trường sai | Trích xuất, chuẩn hóa, độ chính xác, khả năng giải thích |
| 3 | **JD → ứng viên** | Biểu đồ phễu T0→T1→T2→T3 (số lượng và ms mỗi tầng), shortlist cập nhật dần khi job lazy xong (`pending_extractions`). **Công tắc danh tính**: mặc định chỉ thấy scoring view, mở để xem identity vault (mô phỏng quyền recruiter) | Phễu, lazy extraction, tách danh tính |
| 4 | **Phân bổ M–N** | Thanh trượt `cap_j`, `max_jobs_per_cv`, ngưỡng điểm, tối thiểu mỗi JD (bật thì khóa solver về CP-SAT), chọn solver. Kết quả dạng Sankey CV→JD, tổng điểm, thời gian giải, so sánh giữa các solver | Giải chính xác, thời gian giải |
| 5 | **Hộp việc recruiter** | Danh sách user task "duyệt shortlist" và "duyệt phân bổ". Duyệt, hoặc ghi đè kèm lý do (bắt buộc), là hoàn thành user task trong simulator. Ở chế độ demo, màn hình này thay cho recruiter mock | Human-in-the-loop, không auto-reject, audit |
| 6 | **Vận hành** | Độ sâu 3 hàng đợi ưu tiên, CV/phút, tok/s, ETA backfill (§10.3), nhiệt độ/xung GPU, p95 API, độ cũ cache, kết quả bias test mới nhất, `manifest_hash` đang chạy | Điểm nghẽn và năng lực |

**Chế độ demo và kịch bản** (`src/screening_matching/demo/`, cấu hình `configs/demo.toml`, chạy `uv run poe ui-build` rồi `uv run poe demo [--backend llm] [--recruiter-mock]`, mở http://127.0.0.1:8000):

- **Đồng hồ tua nhanh** (ví dụ 1 ngày = 5 phút) cho timer và luồng CV đến. Kịch bản **tái lập được bằng seed**.
- Có thể chạy bằng **IR dựng sẵn** (lấy từ ground truth, hoặc từ một lần trích xuất đã cache) để demo trôi chảy khi không có GPU. UI phải hiện rõ nhãn "replay" khi đó.
- Kịch bản mặc định **"Một ngày làm việc"**:
  1. 200 CV mới đổ vào trong ngày. Quan sát hàng đợi `cv-extract-new` và N–1 cập nhật cache.
  2. Mở một JD mới. Phễu chạy, shortlist hiện dần trong khi lazy extraction chạy.
  3. Recruiter duyệt shortlist và ghi đè một ứng viên kèm lý do.
  4. Timer kích hoạt phân bổ M–N; recruiter duyệt kết quả.
  5. Đổi trọng số chấm điểm. Màn hình Vận hành cho thấy chỉ T2 chạy lại, không trích xuất lại.
  6. Một job trích xuất lỗi giả lập: retry, rồi vào dead-letter, rồi được xử lý thủ công.

**Cách demo chạy:**

- `poe demo` sao chép DB chính sang `data/demo.sqlite`, xóa IR của 200 CV mới và của 50% CV lớp T còn lại (kho chưa backfill xong, để phễu có việc lazy), xóa shortlist của JD sẽ mở. API, SSE và UI tĩnh chạy trong một tiến trình.
- Worker chạy nền: một luồng CPU (hành động kịch bản, timer, N–1, phễu, M–N) và worker GPU. Chế độ LLM có một luồng cho mỗi slot, mỗi luồng lấy một job như External Worker. Chế độ replay có một luồng, bị token bucket theo giờ mô phỏng giới hạn ở R đo được (`replay_rate_cv_per_min`), để hàng đợi trông như khi chạy GPU thật.
- Hai CV đến sớm nhất là CV lỗi giả lập (bước 6). Bước 5 đổi trọng số trong bộ nhớ (`[one_day.weights]`) rồi chấm lại T2 mọi JD; phiên ghi lại số job trích xuất tạo thêm (kỳ vọng 0).
- Đã kiểm trên DB đầy đủ ở chế độ replay: chạy trọn 6 bước từ UI; đổi trọng số chấm lại 50 JD trong 2,4 s, 0 job trích xuất mới; mỗi lần mở danh tính có một dòng `audit_log`. Chế độ `--backend llm` chưa chạy trọn kịch bản (GPU bận benchmark).
- Text sau parse ở màn 2 đã che danh tính phía server.

**Quyền riêng tư trên UI:**

- Dữ liệu tổng hợp nhưng vẫn cư xử như dữ liệu thật: danh tính chỉ hiện ở màn 3 (khi bật công tắc) và màn 5.
- Mọi lần mở danh tính đều ghi vào `audit_log`.
- Tuổi và năm sinh chỉ hiển thị, có ghi chú "không dùng để chấm".

**Ngoài phạm vi:** đăng nhập/phân quyền thật, chạy tốt trên mobile, đa ngôn ngữ cho giao diện (UI bằng tiếng Việt).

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
- Kèm thêm: so sánh các model trong bake-off (Vulkan, Q4_K_M).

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
- **Dự báo** (theo công thức §10.3):
  - Thời gian backfill 400k CV, và phần trong cửa sổ T0.
  - Thời gian xử lý 200 CV/ngày.

**Kết quả ablation (M2, Qwen3-4B-2507, 48 CV dev chia đều VN/EN, mỗi arm chạy một lần):**

| Arm | `-np` | Hợp lệ | F1 kỹ năng | Đúng số năm | Input chưa cache/CV | Prefill ms/CV | TTFT p50 ms | TPOT ms | CV/phút |
|---|---|---|---|---|---|---|---|---|---|
| A0 | 1 | 0,92 | 0,943 | 0,88 | 2.124 | 571 | 565 | 10,6 | 10,3 |
| A1 | 1 | 1,00 | 0,989 | 0,96 | 2.124 | 560 | 562 | 10,7 | 10,3 |
| A2 | 1 | 1,00 | 0,989 | 0,96 | 621 | 198 | 191 | 10,7 | 10,9 |
| A3 | 1 | 1,00 | 0,988 | 0,83 | 600 | 185 | 273 | 10,3 | 10,7 |
| A0 | 4 | 0,90 | 0,932 | 0,85 | 2.124 | 649 | 645 | 19,3 | 22,9 |
| A1 | 4 | 1,00 | 0,989 | 0,96 | 2.124 | 647 | 645 | 19,5 | 22,5 |
| A2 | 4 | 1,00 | 0,989 | 0,94 | 717 | 279 | 236 | 17,0 | **26,5** |
| A3 | 4 | 1,00 | 0,988 | 0,83 | 637 | 225 | 303 | 16,1 | 26,7 |
| A0 | 8 | 0,90 | 0,932 | 0,85 | 2.124 | 722 | 711 | 41,2 | 21,5 |
| A1 | 8 | 1,00 | 0,989 | 0,96 | 2.124 | 738 | 709 | 41,9 | 20,6 |
| A2 | 8 | 1,00 | 0,989 | 0,94 | 845 | 382 | 273 | 36,9 | 23,7 |
| A3 | 8 | 1,00 | 0,989 | 0,83 | 685 | 321 | 349 | 31,1 | 27,5 |

Mức `-np 2` nằm giữa hai mức 1 và 4 và có cùng xu hướng (xem `benchmarks/results/extraction/ablation.json`).

Kết luận:

- **Grammar (A0 → A1) gần như không tốn gì** (TPOT +1–2%) và có lợi rõ: output hợp lệ tăng từ 0,90–0,92 lên 1,00, F1 kỹ năng từ 0,93 lên 0,99. Một output không hợp lệ làm mất trắng cả CV đó. Giữ grammar.
- **Prefix cache (A1 → A2)** giảm input chưa cache 71% (2.124 → ~620 token/CV) và TTFT 2,6–2,9 lần, chất lượng giữ nguyên. Thông lượng chỉ tăng 6–18%, vì decode (~490 token output/CV) mới là phần chính (§10.1). KV hit rate đo được 0,60–0,71, sát trần P/(P+C).
- **Prompt compact (A3)** không đáng: prefix đã được cache, nên rút prompt chỉ nhanh thêm 0–16%, trong khi đúng số năm giảm từ 0,96 xuống 0,83 và giá trị không có căn cứ tăng. Giữ prompt verbose.
- **Song song:** pipeline thật đạt đỉnh quanh `-np 4` (26,5 CV/phút với A2), còn `-np 8` chậm hơn (23,7; bake-off 300 CV cũng ra 23,0). Mức này thấp hơn số M0 (32 CV/phút ở `-np 16`, §10.5). TPOT ở `-np 8` là 37 ms, gần gấp đôi số M0, vì prompt thật dài hơn và có thêm grammar. Telemetry của `poe extract` lớp T ở `-np 16` xác nhận điều này (TPOT ~125 ms, ~15,5 CV/phút), nên `profiles.throughput` đổi sang `-np 4` (§10.5).

### 5.3 Chất lượng matching (lớp S và T)

- NDCG@10/20, Recall@50/100, MAP so với `gt_pair_relevance`.
- Chạy trên **IR oracle** (ground truth) và trên **IR trích xuất** (lớp T). Chênh lệch giữa hai kết quả = phần chất lượng mất do trích xuất.
- **Recall của T1** tại K = 500/1.000/2.000. Phễu không được làm rơi ứng viên có nhãn ≥2.
- So với baseline: BM25 thuần, heuristic đầy đủ, ablation từng thành phần heuristic.

**Kết quả lớp S (M3, IR oracle, 50 JD, trọng số `w1`, cửa sổ T0 = 6.006 CV):**

| Xếp hạng | NDCG@10 | NDCG@20 | Recall@50 | Recall@100 | MAP |
|---|---|---|---|---|---|
| BM25 thuần (= T1) | 0,325 | 0,353 | 0,171 | 0,314 | 0,285 |
| Heuristic đầy đủ | **0,888** | **0,908** | 0,465 | 0,693 | **0,815** |
| Bỏ `seniority` | 0,605 | | | | 0,628 |
| Bỏ `nice_to_have` | 0,689 | | | | 0,789 |
| Bỏ `location` | 0,773 | | | | 0,824 |
| Bỏ cổng must-have | 0,874 | | | | 0,750 |
| Bỏ `years` | 0,869 | | | | 0,721 |

- Recall@50/100 thấp là do mỗi JD có nhiều CV nhãn ≥ 2 hơn K, không phải do xếp sai.
- Thành phần đóng góp nhiều nhất là seniority và nice-to-have. Cổng must-have và years chủ yếu
  nâng MAP (đẩy CV thiếu yêu cầu xuống), ít tác động lên top 10.
- **Recall T1** (BM25, trong cửa sổ): 0,800 / 0,913 / 0,978 tại K = 500 / 1.000 / 2.000, 19,7 ms/JD.
  Ở K = 2.000 vẫn rơi 200 cặp nhãn ≥ 2 trên 50 JD (2,2%), nên **chưa đạt** yêu cầu "không rơi".
  Với `t2_scope = "window"` (mặc định), T2 chấm mọi CV đã trích xuất trong cửa sổ, không phụ thuộc
  T1. T1 chỉ còn quyết định CV **chưa** trích xuất nào được trích xuất lazy, nên phần rơi chỉ ảnh
  hưởng tới CV cũ chưa có IR.
- Cả kho 50k (bỏ T0): recall T1 tại 2.000 chỉ còn 0,596. Lý do: kỹ năng phổ biến khớp quá nhiều CV.
  Điều này khẳng định T0 là bắt buộc (B7).

**Kết quả lớp T (M7, 2.998 CV trích xuất bằng Qwen3-4B-2507 `throughput` `-np 4`, cùng 50 JD):**

| IR | NDCG@10 | NDCG@20 | Recall@50 | Recall@100 | MAP |
|---|---|---|---|---|---|
| Oracle | 0,901 | 0,915 | 0,702 | 0,862 | 0,819 |
| Trích xuất | 0,805 | 0,835 | 0,657 | 0,835 | 0,745 |
| **Mất do trích xuất** | −0,096 | −0,080 | −0,044 | −0,027 | −0,073 |

Phần mất chủ yếu nằm ở đầu bảng xếp hạng (NDCG@10). Recall@100 gần như giữ nguyên, nên shortlist
rộng vẫn chứa gần đủ ứng viên phù hợp. Nguồn: `benchmarks/results/matching/quality_{s,t}.json`.

### 5.4 Độ trễ online

- Dùng **open-loop**: bộ sinh tải Python (`benchmarks/load_search.py`, asyncio + httpx) phát request theo lịch cố định (constant arrival rate, khoảng cách Poisson có seed), đo latency từ **thời điểm theo lịch** chứ không từ lúc gửi thật, để chống coordinated omission. Không cài thêm k6/wrk2.
- Warm-up được loại khỏi kết quả. Mỗi mức tải chạy ≥60 giây, ≥10.000 request; lặp 3 lần.
- Quét nhiều mức RPS để tìm điểm gãy; vẽ đường latency–throughput.
- p50/p95/p99 cho 1–N (K = 10/50/100, có và không có filter) và N–1.
- Quy mô lớp S: 5k / 50k / 400k.
- Báo cáo **thời gian DB** và **tổng thời gian end-to-end** riêng.
- Bộ sinh tải phải chạy tách biệt với server (máy khác, hoặc giới hạn CPU affinity cho từng bên), để công cụ đo không làm méo p99. Ghi cấu hình này vào kết quả.
- Thêm baseline "không cache": chấm trực tiếp T2 trên top T1 (`poe bench-nocache`).
- Trên Windows, `asyncio.sleep` thức theo nhịp đồng hồ ~15,6 ms. Bộ sinh tải vì thế ngủ thô tới gần
  hạn rồi chờ bận tới đúng giờ. Lịch được chia cho nhiều tiến trình (`--procs`, mặc định 8) có
  chung mốc bắt đầu, vì một tiến trình asyncio + httpx bão hòa trước server. Trước khi sửa, độ trễ
  gửi p99 là 22 ms ở 100 RPS. Sau khi sửa còn ~1 ms ở 1.600 RPS.
- Quét dừng ở mức đầu tiên có p99 > `--stop-p99-ms` (mặc định 1 s). Khi đã quá điểm gãy, hàng đợi
  chỉ dài thêm, và mỗi mức cao hơn mất nhiều phút để xả mà không cho thêm thông tin.

**Kết quả từng phần (M7, kho 5k; chưa đo 50k và 400k):**

- Server: 12 worker uvicorn ghim lõi 0–11.
- Bộ sinh tải: 8 tiến trình ghim lõi 12–23.
- Hỗn hợp request theo `MIX` trong `load_search.py`: 80% 1–N, 20% N–1.
- Mỗi lần chạy: 60 s đo sau 10 s warm-up.

| RPS | Request/lần | e2e p50 | e2e p95 | e2e p99 | Server p50 | Server p95 | DB p95 |
|---|---|---|---|---|---|---|---|
| 200 (×4 lần) | ~12.000 | 3,5–3,6 ms | 7,0 ms | 7,5–8,0 ms | 0,64–0,67 ms | 3,9–4,0 ms | 3,3 ms |
| 800 (×3) | ~47.800 | 3,6–3,7 ms | 7,4–7,7 ms | 8,8–9,4 ms | 0,62–0,68 ms | 4,2–4,6 ms | — |
| 1.600 (×3) | ~95.500 | 4,7 ms – 136 s | 95–451 s | 116–493 s | 0,70–0,86 ms | 4,4–5,5 ms | — |

- **Điểm gãy nằm giữa 800 và 1.600 RPS** ở cấu hình này. Ở 1.600 RPS, thời gian xử lý trong server
  gần như không đổi, nhưng hàng đợi trước worker dài ra không giới hạn.
- Khoảng ~3 ms giữa e2e và thời gian server là chi phí client httpx và HTTP stack trên Windows.
- **Không cache** (một lõi, chấm trên top T1 có IR, trung bình 460 CV/JD): p50 14,7 ms, p95 17,3 ms,
  p99 18,1 ms. Trong đó T1 chiếm 3,4 ms và T2 chiếm 11,1 ms. Đọc từ `match_topk` nhanh hơn ~20 lần
  so với thời gian server (0,66 ms).
- Hàng 200 RPS có một lần lấy từ `benchmarks/results/load/s5k.json`. Các hàng còn lại lấy từ log của
  lượt chạy trước khi có cơ chế ghi sau mỗi lần (log đó đã bị ghi đè). Nguồn baseline:
  `benchmarks/results/nocache/s5k.json`.
- **Còn thiếu:** quy mô 50k và 400k, phân vị theo từng loại request, và mức chia mịn quanh điểm gãy
  (1.000–1.400 RPS).

### 5.5 M–N

- Thời gian giải (wall time) theo lưới: số JD ∈ {10, 30, 50} × số ứng viên mỗi JD ∈ {500, 1.000, 2.000} × `cap_j` ∈ {1, 5, 20}.
- So **tổng điểm** giữa min-cost flow, LSA và CP-SAT để kiểm chứng tính tối ưu. Nếu có chạy metaheuristic thì báo gap%.
- **Không đo p99 dưới tải**, vì đây là job batch.

**Kết quả (M3, 27 ô lưới, `max_jobs_per_cv = 1`, ngưỡng điểm 0,3, CP-SAT giới hạn 30 s):**

- Cả 27 ô: ba solver đều tối ưu và cho **cùng tổng điểm** (lệch ≤ 2·10⁻⁶, do làm tròn điểm ×10.000
  của min-cost flow). CP-SAT luôn đạt gap 0 trong giới hạn thời gian.

| Ô lưới (JD × ứng viên/JD × `cap_j`) | Min-cost flow | LSA | CP-SAT |
|---|---|---|---|
| 10 × 500 × 1 | 9 ms | 3 ms | 110 ms |
| 30 × 1.000 × 5 | 37 ms | 33 ms | 1,4 s |
| 50 × 2.000 × 1 | 108 ms | 62 ms | 2,4 s |
| 50 × 2.000 × 20 (lớn nhất, 100k cạnh) | 125 ms | 323 ms | 13,0 s |

- Min-cost flow tăng gần tuyến tính theo số cạnh và hầu như không phụ thuộc `cap_j`.
- LSA nhanh nhất khi `cap_j` nhỏ, nhưng phải nhân bản cột theo `cap_j` nên chậm dần khi `cap_j` lớn.
- CP-SAT chậm hơn 20–100 lần. Chỉ đáng dùng khi thêm ràng buộc phi tuyến (§2.2).
- Kết luận: giữ **min-cost flow** làm mặc định. Một đợt M–N cỡ PoC giải xong trong vài trăm ms,
  nên không cần metaheuristic. Nguồn: `benchmarks/results/matching/assignment.json`.

### 5.6 N–1 (ingest đến cache)

- Thời gian từ khi CV vào đến khi `match_topk` được cập nhật, tách theo từng bước: parse / extract / normalize / score / write.
- Mô phỏng 200 CV dồn trong 1 giờ cao điểm; đo hàng đợi và độ trễ p95.

**Kết quả (M7):**

- Bước CPU đo trên 200 CV thật của kho 50k.
- Bước trích xuất lấy phân phối thời gian từ telemetry của 3.013 request `poe extract` (`-np 4`).
- Mô phỏng đưa CV qua 4 slot GPU.

| Bước | Trung bình | p95 |
|---|---|---|
| parse | 7,0 ms | 10,3 ms |
| extract (1 slot) | 10,8 s | 15,1 s |
| normalize | 0,6 ms | 0,5 ms |
| score + write (`match_topk`, 50 JD) | 333 ms | 406 ms |

| Kịch bản | e2e p50 | e2e p95 | e2e p99 | Chờ GPU p95 | Hàng đợi GPU tối đa | Thời gian xong |
|---|---|---|---|---|---|---|
| 200 CV, Poisson trong 1 giờ cao điểm | 9,2 s | **14,8 s** | 57,0 s | 0 s | 1 | 1 giờ |
| 200 CV nộp cùng lúc (dồn cục) | 232 s | 563 s | 579 s | 555 s | 196 | 9,8 phút |

- Ở tải cao điểm dự kiến, GPU gần như không phải xếp hàng. Độ trễ ≈ thời gian trích xuất một CV.
- Khi 200 CV đến cùng một lúc, 4 slot xử lý hết trong khoảng 10 phút. CV cuối có kết quả sau ~9,6 phút.
- Score + write chiếm < 4% thời gian, nên không phải điểm nghẽn.
- Nguồn: `benchmarks/results/matching/n1.json`.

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

**Kết quả (M7, 40 CV gốc × 5 thuộc tính, 50 JD, shortlist top 50, pool 6.360 CV):**

- **Mức chấm (IR oracle):** cả 5 thuộc tính đều cho IR trùng 100%, chênh điểm 0, chênh hạng 0,
  impact ratio 1,0. Scoring view loại đúng các trường nhạy cảm.
- **Proxy tuổi:** thêm năm kinh nghiệm chỉ tăng điểm ở ô **dưới** yêu cầu (482/1.506 ô). Ở 494 ô
  đã đạt yêu cầu thì không ô nào tăng. Điểm years bão hòa ở yêu cầu, nên không thưởng thâm niên
  vượt mức.
- **Ảnh:** chưa đo, vì CV văn bản tổng hợp không mang ảnh.
- **Mức trích xuất** (Qwen3-4B-2507, `throughput` `-np 4`):

| Thuộc tính | IR trùng | Cặp đổi điểm | Chênh điểm max | Impact ratio |
|---|---|---|---|---|
| Giới tính (tên) | 72,5% | 6/40 | 0,25 | 0,963 |
| Dân tộc (tên) | 65,0% | 10/40 | 0,25 | 1,000 |
| Năm sinh | 77,5% | 6/40 | 0,21 | 0,962 |
| Quê quán | 75,0% | 6/40 | 0,25 | 1,000 |
| Template | 45,0% | 15/40 | 0,14 | 1,000 |

Mọi impact ratio ≥ 0,96, trên ngưỡng 0,8. Không có cặp nào bị lỗi output.

Có một điểm chưa tách được. Chế độ `throughput` tự nó chỉ tái lập byte 80% (§5.9), nên một phần
chênh lệch trong cặp có thể do batching/cache chứ không do thuộc tính. Muốn tách riêng tác động của
thuộc tính thì chạy `poe bias-test --extract --mode audit` (kết quả ghi vào `bias-audit.json`).

Template cho chênh lệch lớn nhất. Điều này hợp lý, vì PDF cổ điển và DOCX dạng bảng sinh ra text
đầu vào có bố cục khác hẳn nhau. Đây là độ bền của trích xuất theo bố cục, không gắn với một nhóm
người.
Nguồn: `benchmarks/results/bias.json`.

### 5.9 Tái lập

- Chế độ `audit`: chạy golden set 2 lần → tỷ lệ `output_sha256` trùng nhau.
- Chế độ `throughput`: đo cùng tỷ lệ đó để thấy mức lệch do batching và cache. Ghi rõ đây là hành vi đã biết, không phải lỗi.

**Kết quả (M2, golden set 50 CV, Qwen3-4B-2507, mỗi chế độ chạy 2 lần):**

| Chế độ | Output trùng byte | Hợp lệ | F1 kỹ năng (lần 1 / lần 2) | CV/phút |
|---|---|---|---|---|
| `audit` (`-np 1`, không prefix cache) | **100%** | 1,00 | 0,983 / 0,983 | 10,3 |
| `throughput` (`-np 8`, prefix cache) | 80% | 1,00 | 0,989 / 0,986 | 22,5–22,8 |

Như dự kiến, `audit` tái lập từng byte. Ở `throughput`, 10/50 CV có output khác giữa hai lần do thứ tự batch và trạng thái cache khác nhau, nhưng chất lượng chỉ lệch 0,003 F1. Khi cần bằng chứng (khiếu nại, kiểm toán), chạy lại CV đó ở chế độ `audit`. Nguồn: `benchmarks/results/extraction/repro.json`.

---

## 6. Sinh `docs/DESIGN_DRAFT.md`

`docs/build_design_draft.py` đọc `manifest.json`, `telemetry.jsonl` và `benchmarks/results/*.json`, rồi sinh bản thiết kế nháp gồm:

1. **Kiến trúc:** sơ đồ 3 tầng, phễu và 3 luồng; bảng ánh xạ từ simulator sang Flowable (external worker topic, user task, timer, event).
2. **Dữ liệu và schema:** `ir_schema.json`, scoring view và identity vault, các stage key.
3. **Độ chính xác:** §5.1, §5.3, kết quả bake-off model.
4. **Hiệu năng:** §5.2 (kèm dự báo backfill), §5.4, §5.5, §5.6, §5.7.
5. **Công bằng và tuân thủ:** §5.8; tự phân loại rủi ro theo Luật AI 134/2025 kèm lý do; thông báo dùng AI; TTL lưu trữ.
6. **Phần cứng, phiên bản và năng lực:** trích từ manifest; bảng ngân sách §10.3 tính lại từ `benchmarks/results/capacity.json`.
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
- [ ] Nếu chạy cạnh DB của khách (§4B.1): `cv_id`, `jd_id` có ổn định và không chứa PII không? Có
      `updated_at` hoặc hash để biết CV đổi không? Có nguồn báo CV bị xóa hoặc rút đồng ý không?
- [ ] Tìm kiếm ở DB gốc trả được danh sách `cv_id` kèm thứ hạng cho một JD không, và nhanh cỡ nào?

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
| M0 | Khung repo, `manifest.json` và script tính hash, schema SQLite, **đo năng lực (§10.4)** | `pytest` xanh; manifest sinh tự động; có `benchmarks/results/capacity.json` và chốt mặc định model, số slot, `lazy_cap_per_jd` |
| M1 | Bộ sinh dữ liệu lớp S (5k → 400k) và lớp T (3–5k PDF/DOCX), ground truth, nhãn liên quan | Tạo lại từ seed cho ra đúng cùng hash dữ liệu |
| M2 | Parse, trích xuất, validate, chuẩn hóa; golden set; bake-off model | Có kết quả §5.1, §5.2, §5.9 |
| M3 | Phễu T0–T2, heuristic, `match_topk`, N–1, M–N | Có kết quả §5.3, §5.5, §5.6 |
| M4 | Search API, load test open-loop (Python) | Có kết quả §5.4, §5.7 |
| M5 | BPMN simulator, 3 process, recruiter mock | Chạy end-to-end cả 3 process; job lỗi vào dead-letter đúng |
| M6 | Bias test, `build_design_draft.py` | Có §5.8; `DESIGN_DRAFT.md` sinh ra đầy đủ |
| M7 | Demo UI (§4L): 6 màn hình, SSE, kịch bản "Một ngày làm việc", chế độ replay | Chạy trọn kịch bản mặc định từ UI không lỗi, cả với GPU lẫn replay; mọi lần mở danh tính có trong `audit_log` |

M7 có thể bắt đầu song song sau M5. M7 không được chặn hay làm chậm các mốc benchmark M0–M6.

---

## 9. Rủi ro và giả định chưa kiểm chứng

- Các số 400k CV, 200 CV/ngày, 2.000 CV/tháng là **nghe từ khách, chưa xác nhận**.
- Hiệu năng Vulkan của llama.cpp trên RX 9060 XT: đo ở M0 (§10.4). HIP/ROCm không nằm trong PoC.
- Mức hỗ trợ của llama.cpp với kiến trúc Qwen3.5 (hybrid) và prefix cache trên kiến trúc này: **phải kiểm tra**.
- llama.cpp không có chế độ batch-invariant. Chế độ `throughput` có thể cho output khác nhau giữa các lần chạy; đây là hành vi đã biết.
- Kết quả "Qwen3-0.6B fine-tune vượt Qwen3-4B zero-shot" (arXiv 2510.09722) là **preprint**. Fine-tune để giai đoạn 2.
- Số hiệu điều khoản của Luật 91/2025, Nghị định 356/2025 và Luật AI 134/2025 lấy từ bình luận của các công ty luật. Cần **đối chiếu văn bản chính thức** trước khi đưa vào tài liệu cho khách.
- Đường dẫn REST External Worker của Flowable mới xác nhận qua nguồn thứ cấp.
- Dữ liệu tổng hợp có thể "sạch" hơn CV thật. Cần một tập CV thật đã ẩn danh ở giai đoạn sau để đo lệch phân phối; việc này nằm ngoài PoC.
- Mọi con số ở §10 là **ước tính theo nguyên lý**. Chúng sẽ được thay bằng số đo M0 ngay khi có.

---

## 10. Mô hình năng lực và điểm nghẽn

Mục này nói trước hệ thống sẽ nghẽn ở đâu, để thiết kế quanh điểm nghẽn thay vì chỉ phát hiện ra lúc benchmark. Bước đo năng lực ở M0 (§10.4) thay các ước tính dưới đây bằng số thật. `DESIGN_DRAFT.md` tự tính lại bảng ngân sách §10.3 từ các số đo đó.

### 10.1 Điểm nghẽn số 1: decode của SLM, không phải prefill

Khi decode, mỗi token sinh ra đều phải đọc lại toàn bộ trọng số model, nên tốc độ bị **băng thông bộ nhớ** chặn. RX 9060 XT có khoảng 320 GB/s [KIỂM TRA]:

| Model (ước tính) | Kích thước trọng số | Trần lý thuyết 1 luồng | Thực tế dự kiến |
|---|---|---|---|
| ~4B Q4_K_M | ~2,5 GB | ~128 tok/s | ~60–90 tok/s |
| ~4B Q8_0 | ~4,3 GB | ~75 tok/s | ~40–55 tok/s |

Với mỗi CV (prefix ~1.000 token, CV trung vị ~500 token, output ~400 token):

- Decode tốn ~5–6 giây, prefill ~1 giây. **~85% thời gian là decode.**
- Prefix cache chỉ tiết kiệm phần prefill, ước tính ~5–10% tổng thời gian.

**Hệ quả thiết kế.** Đòn bẩy chính là **giảm số token output mỗi CV** và **tăng batch**:

1. Chỉ trích xuất các trường dùng cho chấm điểm hoặc hiển thị. Không chép lại mô tả công việc dài.
2. Grammar không cho phép khoảng trắng thừa (JSON một dòng).
3. Thử output dạng con trỏ (số dòng thay cho đoạn trích) ở P2.
4. Chạy nhiều slot song song. Batch dùng chung một lần đọc trọng số, nên tổng throughput có thể tăng ~2–4 lần [ước tính].
5. Tùy chọn: speculative decoding với draft model nhỏ cùng họ. [KIỂM TRA] có chạy cùng grammar không, có ảnh hưởng tái lập không.

Metric **output token/CV** được nâng lên thành metric chính của §5.2.

### 10.2 Danh sách điểm nghẽn và cách xử lý trong thiết kế

| # | Điểm nghẽn | Nguyên nhân | Xử lý (đã đưa vào module) |
|---|---|---|---|
| B1 | Decode SLM | Bị băng thông chặn (§10.1) | Tối thiểu output, nhiều slot (§4C) |
| B2 | **Trích xuất lazy khi mở JD** | T1 trả ~2.000 CV, phần lớn có thể là CV cũ chưa trích xuất. ~1.700 CV ≈ ~1 giờ/JD; 50 JD mở cùng lúc thì không kịp | Chính sách lazy (§2.3): T0 mặc định chỉ cửa sổ gần đây, giới hạn `lazy_cap_per_jd`, trả kết quả dần |
| B3 | VRAM giới hạn số slot | KV cache ~144 KB/token (f16, kiến trúc kiểu Qwen3-4B [ước tính]). 8 slot × 6k token ≈ 7 GB, cộng trọng số | KV cache q8_0; số slot chọn theo đo M0; CV dài vượt ngưỡng vào hàng đợi riêng ít slot (§4C) |
| B4 | Một GPU cho nhiều loại việc | Backfill, CV mới, lazy theo JD và embedding tranh nhau. llama-server không có độ ưu tiên | Hàng đợi ưu tiên ở tầng worker; embedding chạy trên CPU (§4D, §4H) |
| B5 | Grammar tốn CPU | Grammar sampler chạy trên CPU cho từng token, từng slot | Đo A0 so với A1 theo concurrency; nếu nặng thì llguidance hoặc đơn giản hóa schema (§4C) |
| B6 | SQLite chỉ có một writer | N–1, đối soát, `extraction_runs`, BPMN state, audit cùng ghi → `SQLITE_BUSY` | Một tiến trình ghi duy nhất, ghi theo lô; tách file DB (§4B) |
| B7 | T1 BM25 trên 400k text dài | Kỹ năng phổ biến khớp phần lớn kho; FTS5 phải chấm hết rồi mới sắp xếp | Chỉ index trường kỹ năng/kinh nghiệm; lọc T0 trước; đo ms/truy vấn (§4E) |
| B8 | T2 bằng vòng lặp Python | Parse JSON IR cho ~100k cặp mất vài giây | T2 dạng ma trận thưa (§4E). Khi đó chấm cả 400k×50 với CV đã trích xuất có thể dưới 1 giây [ước tính], nên T1 chủ yếu phục vụ CV chưa trích xuất |
| B9 | p99 của API | Serialize JSON (evidence) và GIL chi phối | Payload gọn, orjson, nhiều worker; công cụ đo tải chạy tách biệt (§4G, §5.4) |
| B10 | Sinh dữ liệu bằng LLM | Viết lời văn 5k CV (~4 triệu token) ≈ ~16 giờ trên chính GPU đó | Lớp S chỉ dùng template; lớp T dùng template + kho câu, LLM chỉ cho một phần nhỏ (§4A) |
| B11 | Chạy dài trên máy cá nhân | Windows sleep, update, máy nóng | Checkpoint/resume theo idempotency key; chặn sleep khi chạy backfill; theo dõi nhiệt độ/xung GPU (§4H) |

**Không phải điểm nghẽn:** M–N bằng min-cost flow (~100k cạnh); parse PDF/DOCX (CPU, song song được). Chỉ CP-SAT có ràng buộc phụ mới cần time limit.

### 10.3 Bảng ngân sách (DESIGN_DRAFT tự tính từ số đo M0)

Ký hiệu: `R` là số CV/phút đo được ở số slot tối ưu; `N_win` là số CV trong cửa sổ T0; `u` là số CV chưa trích xuất trong top T1 của một JD.

| Đại lượng | Công thức | Ví dụ với R ≈ 25 CV/phút [ước tính] |
|---|---|---|
| CV mới hằng ngày | 200 / R | ~8 phút |
| Backfill cửa sổ T0 | N_win / R (N_win ≈ 24 × 2.000 ≈ 48k) | ~1,3 ngày chạy liên tục |
| Backfill toàn kho | 400.000 / R | ~11 ngày chạy liên tục |
| Độ trễ để có shortlist đầy đủ khi mở 1 JD | min(u, lazy_cap) / R | lazy_cap = 200 → ~8 phút |
| Mở 50 JD cùng lúc | 50 × min(u, lazy_cap) / R | ~6,7 giờ → cần trả kết quả dần |
| Số slot tối đa | (VRAM − trọng số − dự phòng) / (KV/token × n_ctx_slot) | Đo ở M0 |

### 10.4 Bước đo năng lực ở M0

Bước này chạy **trước khi viết pipeline**, dùng `benchmarks/bench_capacity.py`. Nó đo:

1. Decode tok/s và prefill tok/s ở `-np` ∈ {1, 2, 4, 8, 12, 16} (Vulkan, Q4_K_M) bằng `llama-batched-bench`.
2. Số output token mỗi CV với schema nháp, cho CV ngắn/trung vị/dài, tiếng Việt và tiếng Anh.
3. VRAM theo số slot và `n_ctx`, với KV cache f16 và q8_0. Đo bằng bộ đếm `GPU Adapter Memory` của Windows (chênh trước/sau khi nạp model); giá trị free của `--list-devices` là tĩnh nên không dùng được.
4. Chênh TPOT khi bật grammar, theo số slot (đo B5).
5. Thời gian một truy vấn FTS5 trên 400k text của lớp S (đo B7).

Đầu ra là `benchmarks/results/capacity.json` (số đo thô từng mục ở `benchmarks/results/capacity/`, không commit). Kế hoạch đo nằm trong `configs/capacity.toml`; chạy bằng `uv run poe bench-capacity` (tùy chọn `--only <mục>`). Từ đó chốt mặc định cho model, lượng tử, số slot, `lazy_cap_per_jd` và cửa sổ T0, trước khi sang M1.

### 10.5 Kết quả đo M0 (b12633, Vulkan, Q4_K_M, RX 9060 XT)

Số đo thô ở `benchmarks/results/capacity/` (không commit); chạy lại bằng `uv run poe bench-capacity`. Mỗi nhóm CV chỉ có 2–3 mẫu, nên các số output token và tỷ lệ JSON hợp lệ là **chỉ báo**, sẽ đo lại trên tập dev lớp T ở M2.

| Đại lượng | Qwen3-4B-2507 | Qwen3.5-9B |
|---|---|---|
| Decode 1 luồng (tok/s) | ~98 | ~52 |
| Prefill (tok/s) | ~3.800 | ~2.100 |
| Prompt mỗi CV (token) | ~1.600 | ~1.600 |
| **Output mỗi CV (token, trung bình)** | **~707** (ngắn ~340–500, dài ~1.000–1.300) | **~831** |
| CV/phút ở np = 1 / 4 / 8 / 16 | 7,9 / 20,9 / 26,6 / **32,2** | 3,6 / 10,4 / 12,9 / 15,5 |
| VRAM tăng thêm, KV f16, 6k ctx/slot, np = 1 / 8 / 16 (GB) | 3,4 / 8,5 / 8,7 | 5,3 / 7,0 / 8,1 |
| JSON hợp lệ không grammar / có grammar | 75–83% / 100% | 100% / 100% |
| TPOT tăng khi bật grammar, np = 1 / 4 | 0,2% / 7,8% | 0,3% / 3,9% |
| Tỷ lệ prefix cache hit | 32–49% | 41–49% |

So với ước tính §10.1: output dài gần **gấp đôi** (~700 thay vì ~400 token), nhưng batch bù lại nhiều hơn dự kiến (×4 ở np = 16 so với np = 1). B5 không phải điểm nghẽn ở np ≤ 4. Grammar là bắt buộc với model 4B (25% output không grammar là JSON hỏng).

**FTS5 (B7).** 400k văn bản × 80 từ, **không lọc T0**, OR 8 từ, lấy top 2.000: p50 433 ms, p95 545 ms, p99 634 ms (build 13,6 s, DB 395 MiB). Xác nhận B7: T0 phải lọc trước `MATCH`, và T1 không nằm trên đường online.

**Mặc định đã chốt (trước bake-off M2):**

- Model: `qwen3-4b-2507-q4km` (nhanh gấp đôi bản 9B; chọn lại theo F1 ở M2).
- ~~`profiles.throughput.n_parallel = 16`~~ (**đã đổi thành 4 ở M2**, xem dưới): quy tắc là số slot nhỏ nhất đạt ≥ 90% thông lượng cao nhất (`near_max_fraction` trong `configs/capacity.toml`). Ở np = 16 mỗi request chỉ còn ~30 tok/s (~25 s/CV), chấp nhận được vì trích xuất là việc nền.
- KV cache f16 (vừa VRAM ở np = 16; q8_0 để dành khi tăng ctx).
- `lazy_cap_per_jd = 200`, cửa sổ T0 = 24 tháng: giữ nguyên.

**Chốt lại ở M2:** trên pipeline thật (prompt verbose ~2.100–2.500 token, grammar, prefix cache), ablation §5.2 đạt đỉnh ở np = 4 (26,5 CV/phút). Còn `poe extract` trên lớp T ở np = 16 đo được TPOT ~125 ms/token, tức ~128 tok/s tổng (np = 4 là ~235), và ~15,5 CV/phút. M0 dùng prompt ngắn hơn và không grammar nên đánh giá cao các mức song song lớn. Theo đúng quy tắc trên, `profiles.throughput.n_parallel = 4`. Chạy lại `poe extract` ở np = 4: **27,1 CV/phút**, TPOT 17,6 ms, 100% hợp lệ (nhanh gấp 1,75 lần np = 16). Backfill toàn kho 400k CV ở mức này mất ~246 giờ (~10 ngày).

Bảng §10.3 với R = 32 CV/phút: CV mới hằng ngày ~6 phút; backfill cửa sổ 48k CV ~25 giờ; backfill toàn kho ~207 giờ (~8,6 ngày); lazy một JD ~6 phút; 50 JD cùng lúc ~5,2 giờ (vẫn phải trả kết quả dần).

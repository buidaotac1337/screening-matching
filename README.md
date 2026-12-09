# screening-matching

PoC sàng lọc và ghép CV–JD: trích xuất CV bằng SLM, chấm điểm và phân bổ ứng viên, tìm kiếm có cache.
Chỉ dùng **dữ liệu tổng hợp**.

- Thiết kế và kết quả đo: [SPEC.md](SPEC.md)
- Quy tắc làm việc (người và agent): [AGENTS.md](AGENTS.md)

Có ba cách chạy, cần thêm dần phần cứng và phần mềm:

| Cách chạy | Cần GPU | Cần model | Dùng để |
|---|---|---|---|
| [1. Demo replay](#1-demo-replay-không-cần-gpu) | Không | Không | Xem luồng, 6 màn hình, kịch bản "Một ngày làm việc" |
| [2. Trích xuất thật](#2-trích-xuất-thật-bằng-slm-cần-gpu) | Có | Có | Trích xuất CV bằng SLM, demo với `--backend llm` |
| [3. Benchmark](#3-benchmark) | Tùy mục | Tùy mục | Đo lại các số trong SPEC §5 |

## Yêu cầu

| Thứ | Phiên bản | Ghi chú |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | ≥ 0.13 | Tự cài Python 3.12 theo `.python-version`. Không dùng `pip`. |
| Node | 24 | Ghim ở `ui/.node-version`, chỉ cần để build UI. |
| pnpm | 12.25.1 | Ghim ở `ui/package.json` (`corepack enable` là đủ). |
| Font TTF có chữ tiếng Việt | | Để sinh PDF lớp T. `local.example.toml` trỏ tới `C:/Windows/Fonts`; máy khác sửa `fonts_dir` hoặc đặt `SM_FONTS_DIR`. |

## 1. Demo replay (không cần GPU)

Replay dựng IR từ ground truth của dữ liệu tổng hợp, nên không gọi model. Mọi bước chạy bằng CPU.

```powershell
uv sync --locked                 # cài môi trường Python đúng theo uv.lock
Copy-Item configs/local.example.toml configs/local.toml   # cấu hình riêng máy; replay chỉ dùng fonts_dir
uv run poe gen-data --force      # sinh 50k CV lớp S + 3k CV lớp T (PDF/DOCX) vào data/
uv run poe oracle-ir             # nạp IR "oracle" cho CV lớp S (thay cho trích xuất)
uv run poe match index           # parse CV, dựng chỉ mục FTS5
uv run poe match funnel          # chạy phễu 1–N cho các JD đang mở, ghi cache match_topk
uv run poe ui-install            # cài gói UI theo pnpm-lock.yaml
uv run poe ui-build              # build UI tĩnh vào ui/dist
uv run poe demo                  # API + UI ở http://127.0.0.1:8000
```

Trên máy đo (CPU 24 luồng), bốn bước dữ liệu mất khoảng 4 phút: `gen-data` ~3 phút, `oracle-ir` ~6 s,
`match index` ~50 s, `match funnel` ~2 s. Không cần GPU.

Mở http://127.0.0.1:8000 rồi bấm **Chạy "Một ngày làm việc"**. Chọn tốc độ đồng hồ mô phỏng ở ô bên
cạnh; nút **Tới timer M–N** nhảy tới lần phân bổ kế tiếp.

| Màn hình | Xem gì |
|---|---|
| 1. Luồng | 3 process BPMN; số trên mỗi nút là job đang chạy, lỗi, dead-letter, task mở. Bấm nút để xem instance |
| 2. Theo dấu một CV | File gốc → text sau parse → IR → chuẩn hóa kỹ năng → điểm với từng JD |
| 3. JD → ứng viên | Phễu T0→T3, shortlist, công tắc xem danh tính (mỗi lần mở ghi `audit_log`) |
| 4. Phân bổ M–N | Chỉnh `cap_j`, ngưỡng điểm, chọn solver, sơ đồ Sankey CV→JD |
| 5. Hộp việc recruiter | Task duyệt shortlist và duyệt phân bổ |
| 6. Vận hành | Hàng đợi, dead-letter, p50/p95 của API, ETA backfill |

Tùy chọn của `poe demo`: `--recruiter-mock` để task duyệt tự hoàn thành, `--port` để đổi cổng,
`--db` để dùng DB khác.

Dữ liệu sinh lại từ seed trong `configs/generator.toml`, nên cùng seed và cùng code bộ sinh cho cùng hash
(`data/mock_db.dataset.json`, mục `digest.total`). Quy mô đầy đủ: `uv run poe gen-data --s-cvs 400000 --force`.

## 2. Trích xuất thật bằng SLM (cần GPU)

Cần GPU hỗ trợ Vulkan (đã đo trên RX 9060 XT 16 GB) và
[llama.cpp](https://github.com/ggml-org/llama.cpp/releases) bản Vulkan, build b12633.

1. Tải model GGUF về một thư mục ngoài repo. Danh mục, revision và sha256 nằm trong
   `configs/models.toml`. Tối thiểu cần model mặc định `qwen3-4b-2507-q4km` (Qwen3-4B-Instruct-2507,
   Q4_K_M) và model embedding `bge-m3-q8`. Đường dẫn trong thư mục phải khớp `relative_path`.
2. Sửa `models_dir` và `llama_bin_dir` trong `configs/local.toml` (đã chép ở bước 1). Có thể dùng
   biến môi trường `SM_MODELS_DIR`, `SM_LLAMA_BIN_DIR`, `SM_FONTS_DIR` thay cho file.
3. Chạy:

```powershell
uv run poe manifest --model qwen3-4b-2507-q4km   # ghi configs/manifest.json, kiểm tra sha256 model
uv run poe extract                               # trích xuất 3k CV lớp T (~2 giờ ở 27 CV/phút)
uv run poe demo --backend llm                    # demo, trích xuất CV mới bằng GPU thay vì replay
```

`poe extract` mặc định ở chế độ `throughput` (4 slot, prefix cache). Thêm `--mode audit` để chạy tất
định (1 slot, tái lập từng byte). Mỗi request ghi một dòng vào `benchmarks/telemetry.jsonl`, không có
text CV. Chạy lại thì bỏ qua CV đã có IR.

## 3. Benchmark

Kết quả ghi vào `benchmarks/results/` (không commit). Số liệu đã đo nằm trong SPEC §5 và §10.5.

| Lệnh | SPEC | Cần GPU | Thời gian |
|---|---|---|---|
| `uv run poe bench-capacity` | §10.4 | Có | vài chục phút |
| `uv run poe bench-extract --suite all` | §5.1, §5.2, §5.9 | Có | vài giờ |
| `uv run poe bench-matching --suite s` | §5.3 lớp S | Không | vài phút |
| `uv run poe bench-matching --suite t` | §5.3 lớp T | Không (cần `poe extract` trước) | vài phút |
| `uv run poe bench-assign` | §5.5 | Không | ~2 phút |
| `uv run poe bench-n1` | §5.6 | Không (đọc telemetry) | ~1 phút |
| `uv run poe bench-cache` | §5.7 | Không | vài phút |
| `uv run poe bias-test --extract [--mode audit]` | §5.8 | Có (bỏ `--extract` thì không) | ~15–30 phút |
| `uv run poe bench-nocache --db <db>` | §5.4 baseline | Không | ~1 phút |
| `uv run poe bpmn` | §4G | Không | ~1 phút |
| `uv run poe design-draft` | §6 | Không | vài giây |

**Load test (§5.4).** Server và bộ sinh tải phải chạy trên hai nhóm lõi CPU riêng, để công cụ đo không
làm méo p99. Ví dụ trên máy 24 lõi:

```powershell
uv run poe serve --workers 12 --cpus 0-11
```

```powershell
uv run poe load-search --cpus 12-23 --rates 200,800,1200,1600 --server "workers=12 cpus=0-11"
```

Mỗi mức chạy 60 s sau 10 s warm-up, lặp 3 lần, và dừng ở mức đầu tiên có p99 > 1 s (đã quá điểm gãy).
Để đo kho 5k hoặc 400k, sinh DB riêng bằng `poe gen-data --db data/scale/s5000.sqlite --s-cvs 5000`
rồi truyền `--db` cho cả `serve` và `load-search`.

## Phát triển

```powershell
uv run pre-commit install        # hook pre-commit và commit-msg (một lần)
uv run poe check                 # toàn bộ cổng chất lượng: Python + UI; phải xanh trước mỗi commit
uv run poe fix                   # tự sửa định dạng và lint
uv run poe --help                # liệt kê mọi task
```

Khi sửa UI, chạy `pnpm --dir ui dev` (Vite, proxy API sang cổng 8000) song song với `uv run poe demo`.

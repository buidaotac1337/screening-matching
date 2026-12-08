# screening-matching

PoC sàng lọc và ghép CV–JD: trích xuất CV bằng SLM, chấm điểm và phân bổ ứng viên, tìm kiếm có cache.

- Thiết kế: [SPEC.md](SPEC.md)
- Quy tắc làm việc (người và agent): [AGENTS.md](AGENTS.md)

## Bắt đầu

Cần [uv](https://docs.astral.sh/uv/) ≥ 0.13.

```powershell
uv sync --locked
uv run pre-commit install
uv run poe check
```

## M0: đo năng lực

Cần llama.cpp (Vulkan) và model GGUF ở ngoài repo. Chép `configs/local.example.toml` thành
`configs/local.toml` rồi sửa đường dẫn (hoặc đặt biến môi trường `SM_MODELS_DIR`, `SM_LLAMA_BIN_DIR`).

```powershell
uv run poe migrate                                  # tạo data/mock_db.sqlite
uv run poe manifest --model qwen3-4b-2507-q4km      # sinh configs/manifest.json
uv run poe bench-capacity                           # đo §10.4, ghi benchmarks/results/capacity.json
uv run poe bench-capacity --only fts                # chỉ chạy một mục
```

## M1: dữ liệu tổng hợp

Chỉ dùng dữ liệu tổng hợp. Lớp T cần font TTF có chữ tiếng Việt (`fonts_dir` trong
`configs/local.toml`, mặc định `C:/Windows/Fonts`).

```powershell
uv run poe gen-data --force                       # 50k CV lớp S + 3k CV lớp T vào data/mock_db.sqlite
uv run poe gen-data --s-cvs 400000 --force        # quy mô đầy đủ
```

Hash nội dung ghi ở `data/mock_db.dataset.json`; sinh lại cùng seed phải ra cùng `digest.total`.

Nạp IR "oracle" từ ground truth cho lớp S (để chấm điểm không cần GPU), dựng chỉ mục FTS5 và chạy
phễu cho các JD đang mở:

```powershell
uv run poe oracle-ir
uv run poe match index
uv run poe match funnel
```

## M2: trích xuất bằng SLM

```powershell
uv run poe bench-extract --suite all      # bake-off, ablation A0–A3, tái lập (cần GPU, vài giờ)
uv run poe extract                        # trích xuất lớp T bằng model mặc định (configs/extraction.toml)
```

Mỗi request ghi một dòng vào `benchmarks/telemetry.jsonl` (không có text CV).

## M3–M6: matching, API, BPMN, công bằng

```powershell
uv run poe bench-matching --suite s       # chất lượng phễu trên lớp S (oracle); --suite t sau khi extract
uv run poe bench-assign                   # M–N: min-cost flow / LSA / CP-SAT
uv run poe bench-n1                       # N–1: thời gian từng bước, mô phỏng giờ cao điểm
uv run poe bench-cache                    # chi phí invalidation, độ cũ
uv run poe serve --workers 4 --cpus 0-7   # API ở http://127.0.0.1:8000
uv run poe load-search --cpus 8-11        # open-loop load test (chạy khi serve đang bật)
uv run poe bpmn                           # kịch bản end-to-end của BPMN simulator (replay)
uv run poe bias-test --extract            # kiểm thử thiên lệch, cả mức oracle và mức trích xuất
uv run poe design-draft                   # sinh docs/DESIGN_DRAFT.md từ benchmarks/results
```

## M7: demo UI

Cần Node 24 và pnpm (phiên bản ghim ở `ui/package.json`).

```powershell
uv run poe ui-install
uv run poe ui-build
uv run poe demo                           # replay, không cần GPU; --backend llm để trích xuất thật
```

Mở http://127.0.0.1:8000 và bấm "Chạy Một ngày làm việc". Nhãn REPLAY nghĩa là IR dựng sẵn từ
ground truth. Thêm `--recruiter-mock` nếu muốn task duyệt tự hoàn thành.

Khi sửa UI, chạy `pnpm --dir ui dev` (proxy API sang cổng 8000).

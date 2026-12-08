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

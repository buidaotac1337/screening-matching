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

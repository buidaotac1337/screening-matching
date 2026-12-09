# Quy tắc cho agent và người viết code

Đây là nguồn duy nhất (SSOT) cho quy tắc làm việc trong repo này. `CLAUDE.md` chỉ import file này.
Khi quy tắc thay đổi, sửa ở đây, không chép sang chỗ khác.

## 1. Bối cảnh

- Dự án: PoC sàng lọc và ghép CV–JD. **Thiết kế nằm trong [SPEC.md](SPEC.md)**; đọc mục liên quan
  trước khi viết một module. Code lệch spec thì sửa code, hoặc sửa spec trước rồi mới sửa code.
- Làm theo mốc M0–M7 ở §8 của spec. Mốc M0 (đo năng lực, §10.4) đi trước mọi pipeline.
- Chỉ dùng **dữ liệu tổng hợp**. Không đưa CV thật, PII thật hay bí mật vào repo, log hoặc prompt.

## 2. Môi trường và tái lập

| Thứ | Quy tắc |
|---|---|
| Python | Phiên bản ghim trong `.python-version` (3.12). Không dùng Python hệ thống/conda cho dự án. |
| Gói Python | **Chỉ dùng uv.** Thêm gói: `uv add <gói>` (dev: `uv add --dev <gói>`). Không bao giờ `pip install`. |
| Lock | `uv.lock` được commit. Cài môi trường: `uv sync --locked`. Đổi `pyproject.toml` thì chạy `uv lock` và commit cả hai file. |
| Phiên bản công cụ | Chỉ ghim trong `uv.lock`. Pre-commit và CI đều gọi `uv run --locked`, không ghim phiên bản lần hai. |
| Xuống dòng | LF cho mọi file (`.gitattributes`), trừ `.ps1/.bat/.cmd`. |
| Ngẫu nhiên | Mọi bước ngẫu nhiên nhận seed từ cấu hình (`configs/`). Không dùng seed ngầm định. |
| Model, dữ liệu lớn | Không commit (`.gitignore`). Tải hoặc sinh lại bằng script, kiểm tra sha256 khớp `configs/manifest.json`. |
| Bí mật | Chỉ trong `.env` (đã ignore). Không hard-code. |

## 3. Lệnh

```powershell
uv sync --locked                 # cài môi trường đúng theo lock
uv run pre-commit install        # cài hook pre-commit và commit-msg (một lần)
uv run poe check                 # toàn bộ cổng chất lượng
uv run poe fix                   # tự sửa định dạng và lint
uv run poe --help                # liệt kê mọi task
```

Các task được định nghĩa ở một nơi duy nhất: `[tool.poe.tasks]` trong `pyproject.toml`.
**`uv run poe check` phải xanh trước mỗi commit.** Không tắt luật, không thêm `noqa` hay
`type: ignore` để cho qua; nếu thật sự cần thì ghi mã luật và lý do trên cùng dòng.

## 4. Quy tắc code (mọi ngôn ngữ)

1. **File ngắn:** tối đa **350 dòng** cho mỗi file mã nguồn hoặc cấu hình viết tay. Giới hạn nằm ở
   `[tool.screening_matching.conventions]`, được `tools/check_conventions.py` kiểm tra. Gần chạm
   giới hạn thì tách module theo trách nhiệm, không nén code cho vừa.
2. **SSOT:** mỗi hằng số, ngưỡng, schema, đường dẫn hay cấu hình chỉ khai báo ở một nơi
   (`configs/` hoặc một module hằng số); nơi khác đọc từ đó. Schema IR gốc là `configs/ir_schema.json`;
   llama-server tự dựng grammar từ schema này (trường `json_schema`), repo không giữ file GBNF.
3. **DRY:** logic lặp lại lần thứ hai thì tách hàm dùng chung. Không copy-paste giữa các module.
4. **SOLID:**
   - Mỗi module, class, hàm có một trách nhiệm.
   - Phụ thuộc vào abstraction (`typing.Protocol`) ở ranh giới I/O như LLM client, DB, solver,
     để test thay bằng bản giả được.
   - Inject phụ thuộc qua tham số, không tạo global ẩn.
5. **Không barrel:**
   - Python: `__init__.py` chỉ chứa docstring.
   - TS/JS: không có `export ... from`.
   - Luôn import trực tiếp từ module định nghĩa
     (`from screening_matching.matching.scoring import score`).
   - Python cấm import tương đối.
6. **Modular theo tầng:** `ingestion` → `matching` → `api`. Tầng dưới không import tầng trên. Code
   thuần (tính toán) tách khỏi code I/O (file, DB, HTTP, LLM).
7. **Hàm nhỏ:** độ phức tạp mccabe ≤ 10, tối đa 6 tham số. Nhiều hơn thì gom vào dataclass.

## 5. Python

- **Type hint đầy đủ** cho mọi tham số, giá trị trả về và thuộc tính; `mypy --strict` phải qua.
  - Tránh `Any`.
  - Dùng `dataclass(frozen=True, slots=True)` cho dữ liệu, `Protocol` cho giao diện, `Final` cho hằng số.
- **Docstring kiểu Google** cho mọi module, class, hàm và method public (ruff `D`), gồm các mục
  `Args`, `Returns`, `Raises` khi có. Test cũng có docstring một dòng nói điều được kiểm tra.
- **Comment** giải thích *vì sao*, không lặp lại *cái gì*. Không để code bị comment (ruff `ERA`).
- Dùng `pathlib` (không dùng `os.path`), `logging` (không dùng `print`), `datetime` có timezone.
- Exception: ném loại cụ thể, không bắt `Exception` trần.
- Log: không ghi text CV hay PII; dùng ID giả danh (SPEC §4J, §4K).
- Test: `pytest`, đặt trong `tests/`, tên `test_<hành_vi>`. Mỗi module mới có test đi kèm.

## 6. TypeScript (UI, khi tạo `ui/` ở mốc M7)

- **Quản lý gói:**
  - Dùng pnpm. Commit `pnpm-lock.yaml`; cài bằng `pnpm install --frozen-lockfile`.
  - Ghim phiên bản pnpm qua trường `packageManager`, Node qua `engines.node` và file `ui/.node-version` (Node 24).
- **tsconfig:** bật `strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`,
  `noImplicitOverride`, `verbatimModuleSyntax`.
  - Cấm `any` và `@ts-ignore`.
  - Nếu thật sự cần bỏ qua lỗi, dùng `@ts-expect-error` kèm lý do.
- **Lint và format:** Biome là công cụ duy nhất (không dùng ESLint + Prettier song song). Kiểu: `tsc --noEmit`. Test: Vitest.
- **Các task UI** được khai báo trong `ui/package.json`. `poe check` gọi chúng, để cổng chất lượng
  vẫn chỉ có một lệnh.
- **Comment và cấu trúc:**
  - Mọi hàm, component và type được export có TSDoc.
  - Không có `index.ts` re-export; mỗi component một file, tối đa 350 dòng.

## 7. Ngôn ngữ khác

- **SQL:**
  - Schema và migration nằm trong file `.sql` có số thứ tự.
  - Không ghép chuỗi SQL từ đầu vào; luôn dùng tham số.
- **Shell/PowerShell:** hạn chế. Ưu tiên task `poe` hoặc script Python để chạy được trên mọi nền tảng.
- **Ngôn ngữ mới:** khi thêm một ngôn ngữ, bổ sung đủ formatter, linter, type checker (nếu có) và
  lock file vào `poe check`, rồi cập nhật mục này.

## 8. Git

- **Làm trực tiếp trên `main`.** Không tạo nhánh trừ khi được yêu cầu.
- **Không thêm trailer `Co-Authored-By`.** Hook `commit-msg` chặn trailer này.
- **Commit message:**
  - Dòng tiêu đề tiếng Anh, thể mệnh lệnh, ≤ 72 ký tự.
  - Thân message giải thích *vì sao*.
- **Mỗi commit một thay đổi có nghĩa,** và `poe check` phải xanh.
- Không push, không đổi lịch sử đã push, trừ khi được yêu cầu.
- Không commit dữ liệu sinh ra, model, `.env` hay kết quả benchmark (xem `.gitignore`).

## 9. Quy trình cho agent

1. Đọc mục spec liên quan và các file sẽ sửa.
2. Viết test trước hoặc cùng lúc với code.
3. Chạy `uv run poe fix`, rồi `uv run poe check`, và sửa đến khi xanh.
4. Thay đổi thiết kế thì cập nhật `SPEC.md` trong cùng commit.
5. Báo cáo trung thực: lệnh nào đã chạy, phần nào chưa kiểm chứng.

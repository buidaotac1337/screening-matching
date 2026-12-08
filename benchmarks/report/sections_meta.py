"""Mục 5–7 của bản thiết kế nháp: công bằng và tuân thủ, phần cứng và phiên bản, checklist."""

from __future__ import annotations

import json
import re
from pathlib import Path

from benchmarks.report.md import Results, dig, items, num, table

BIAS = "bias.json"
COMPLIANCE = """\
**Tự phân loại rủi ro (Luật AI 134/2025):** hệ thống hỗ trợ sàng lọc và xếp hạng ứng viên tác
động trực tiếp tới cơ hội việc làm, nên được xếp vào nhóm **rủi ro cao** và cần đánh giá sự phù
hợp, giám sát của con người, ghi log và minh bạch với người bị ảnh hưởng. Cách PoC đáp ứng: điểm
số có thành phần và evidence (giải thích được); recruiter duyệt mọi shortlist và phân bổ, ghi đè
kèm lý do, không auto-reject; danh tính tách khỏi phần chấm và mỗi lần mở đều ghi `audit_log`.
[KIỂM TRA] số hiệu điều khoản với văn bản chính thức trước khi gửi khách (SPEC §9).

**Thông báo dùng AI:** cần có trước khi xử lý CV thật (ứng viên được biết CV được trích xuất và
xếp hạng tự động, và có thể yêu cầu người duyệt).

**TTL lưu trữ:** đã thiết kế (chưa thực thi). Luật 91/2025 Điều 25 yêu cầu xóa dữ liệu ứng viên
không trúng tuyển trừ khi họ đồng ý lưu; căn cứ giữ kho ~400k CV cũ cần hỏi khách (§7)."""


def fairness(results: Results) -> str:
    """Mục 5: §5.8 và tuân thủ.

    Args:
        results: Kết quả đo.

    Returns:
        Markdown.
    """
    parts = ["## 5. Công bằng và tuân thủ", "### 5.1 Kiểm thử thiên lệch (§5.8)"]
    data = results.load(BIAS)
    if data is None:
        parts.append(results.missing(BIAS, "uv run poe bias-test --extract"))
    else:
        config, oracle = dig(data, "config"), dig(data, "oracle")
        attributes = len(oracle) if isinstance(oracle, dict) else 0
        parts.append(
            f"{dig(config, 'base_cvs')} hồ sơ gốc × {attributes} thuộc tính; "
            f"shortlist = top {dig(config, 'shortlist_k')} trong kho {dig(config, 'pool')} CV, "
            f"{dig(config, 'jds')} JD; ngưỡng impact ratio {dig(config, 'impact_ratio_floor')}."
        )
        for level in ("oracle", "extraction"):
            block = dig(data, level)
            if isinstance(block, dict):
                parts.append(
                    f"**Mức {level}**" + (f" (arm `{block.get('arm')}`)" if "arm" in block else "")
                )
                parts.append(_bias_table(block))
        proxy = dig(data, "age_proxy")
        leaked = dig(proxy, "cells_at_requirement_score_increased")
        gained = dig(proxy, "cells_below_requirement_score_increased")
        parts.append(
            f"**Proxy tuổi:** thêm năm kinh nghiệm cũ làm tăng điểm ở {leaked} / "
            f"{dig(proxy, 'cells_at_requirement')} cặp (CV, JD) đã đạt mức năm yêu cầu "
            f"(kỳ vọng 0); ở {gained} / {dig(proxy, 'cells_below_requirement')} cặp chưa đạt "
            "yêu cầu thì tăng là hợp lệ."
        )
        skipped = dig(data, "skipped")
        if isinstance(skipped, dict):
            parts.append("Bỏ qua: " + "; ".join(f"`{k}`: {v}" for k, v in skipped.items()))
    parts.append("### 5.2 Tuân thủ")
    parts.append(COMPLIANCE)
    return "\n\n".join(parts)


def _bias_table(block: dict[str, object]) -> str:
    """Bảng thiên lệch theo thuộc tính."""
    rows = [
        [
            name,
            dig(item, "pairs"),
            num(item, "ir_identical_rate"),
            num(item, "max_abs_delta_score"),
            dig(item, "max_abs_delta_rank"),
            num(item, "impact_ratio"),
            dig(item, "passes"),
            dig(item, "invalid_pairs"),
        ]
        for name, item in block.items()
        if isinstance(item, dict)
    ]
    return table(
        [
            "Thuộc tính",
            "Cặp",
            "IR trùng",
            "max |Δđiểm|",
            "max |Δhạng|",
            "Impact ratio",
            "Đạt",
            "Cặp lỗi",
        ],
        rows,
    )


def hardware(results: Results, manifest: Path, telemetry: Path) -> str:
    """Mục 6: phần cứng, phiên bản (manifest), năng lực M0 và tổng hợp telemetry.

    Args:
        results: Kết quả đo.
        manifest: ``configs/manifest.json``.
        telemetry: ``benchmarks/telemetry.jsonl``.

    Returns:
        Markdown.
    """
    parts = ["## 6. Phần cứng, phiên bản và năng lực"]
    data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
    if data is None:
        parts.append("> Chưa có `configs/manifest.json`. Chạy `uv run poe manifest`.")
    else:
        engine, device = dig(data, "engine"), dig(data, "engine", "device")
        model, host = dig(data, "model"), dig(data, "host")
        sha = str(dig(model, "sha256"))[:12]
        rows: list[list[object]] = [
            ["Engine", f"{dig(engine, 'name')} b{dig(engine, 'build')} ({dig(engine, 'backend')})"],
            ["GPU", f"{dig(device, 'description')} ({dig(device, 'total_mib')} MiB)"],
            ["Model", f"{dig(model, 'id')} {dig(model, 'quant')} `{sha}`"],
            [
                "Host",
                f"{dig(host, 'os')}, Python {dig(host, 'python')}, SQLite {dig(host, 'sqlite')}",
            ],
            [
                "Code",
                f"`{str(dig(data, 'code', 'sha'))[:12]}` (dirty: {dig(data, 'code', 'dirty')})",
            ],
            ["manifest_hash", f"`{str(dig(data, 'manifest_hash'))[:16]}`"],
        ]
        parts.append(table(["Thành phần", "Giá trị"], rows))
    capacity = results.load("capacity.json")
    if capacity is not None:
        rows = [
            [
                dig(r, "model_id"),
                dig(r, "parallel"),
                num(r, "cvs_per_min"),
                num(r, "decode_tps_per_sequence"),
                dig(r, "fits"),
            ]
            for r in items(capacity, "throughput")
        ]
        parts += [
            "### Năng lực M0 (`capacity.json`)",
            table(["Model", "np", "CV/phút", "Decode tok/s/luồng", "Vừa VRAM"], rows),
        ]
    parts.append(_telemetry(telemetry))
    return "\n\n".join(parts)


def _telemetry(path: Path) -> str:
    """Tổng hợp telemetry theo model."""
    if not path.is_file():
        return "> Chưa có `benchmarks/telemetry.jsonl` (sinh ra khi chạy trích xuất)."
    groups: dict[str, list[dict[str, object]]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            groups.setdefault(str(record.get("gen_ai.request.model")), []).append(record)
    rows: list[list[object]] = []
    for model, records in sorted(groups.items()):
        count = len(records)
        out_tokens = sum(float(str(i.get("gen_ai.usage.output_tokens", 0))) for i in records)
        valid = sum(1 for i in records if i.get("schema_valid"))
        rows.append([model, count, out_tokens / count, valid / count])
    return "### Telemetry\n\n" + table(["Model", "Request", "Output tok/request", "Hợp lệ"], rows)


def spec_section(spec: Path, number: int) -> str:
    """Trích nguyên một mục cấp 2 của SPEC (checklist §7, rủi ro §9) để không chép tay.

    Args:
        spec: ``SPEC.md``.
        number: Số mục.

    Returns:
        Nội dung mục, tiêu đề hạ một cấp.
    """
    text = spec.read_text(encoding="utf-8")
    match = re.search(rf"^## {number}\. .*?(?=^## |\Z)", text, flags=re.MULTILINE | re.DOTALL)
    if match is None:
        return ""
    body = match.group(0).strip().removesuffix("---").strip()
    return re.sub(r"^(#+) ", r"#\1 ", body, flags=re.MULTILINE)

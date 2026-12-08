"""Mục 1–2 của bản thiết kế nháp: kiến trúc, ánh xạ sang Flowable, dữ liệu và schema."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from benchmarks.report.md import table
from screening_matching.bpmn_sim.definitions import ProcessDef, load_processes

ARCHITECTURE = """```mermaid
flowchart LR
    SRC[CV/JD mới] --> ING[Ingestion<br/>parse → SLM → validate → chuẩn hóa]
    ING --> IR[(ir_scoring<br/>identity_vault)]
    IR --> MAT[Matching<br/>T0 cửa sổ → T1 FTS5 → T2 heuristic]
    MAT --> TOPK[(match_topk)]
    TOPK --> API[Search API]
    MAT --> MN[M–N<br/>min-cost flow / LSA / CP-SAT]
    BPMN[BPMN simulator<br/>External Worker + user task] -.điều phối.-> ING
    BPMN -.-> MAT
    BPMN -.-> MN
```"""

FLOWS = (
    "- **1–N (JD → ứng viên):** đọc `match_topk` đã tính sẵn; JD mới chạy phễu, CV chưa trích "
    "xuất trong top T1 vào hàng lazy (tối đa `lazy_cap_per_jd`).\n"
    "- **N–1 (CV → JD):** CV mới được trích xuất rồi chấm với mọi JD đang mở, chèn vào top-K nếu "
    "đủ điểm.\n"
    "- **M–N:** đợt định kỳ giải bài toán phân bổ có sức chứa trên các cạnh của `match_topk`."
)


def _flowable(node_kind: str, definition: ProcessDef, node_id: str) -> str:
    """Phần tử Flowable tương ứng một nút."""
    node = definition.nodes[node_id]
    if node_kind == "external":
        return f"External worker task, topic `{node.topic}`"
    if node_kind == "user":
        return "User task"
    if node_kind == "boundary_error":
        return f"Boundary error event, errorCode `{node.error_code}`"
    if node_kind == "start" and definition.timer_cycle is not None:
        return f"Timer start event, chu kỳ {definition.timer_cycle}"
    return "Message start event" if node_kind == "start" else "End event"


def architecture() -> str:
    """Mục 1.

    Returns:
        Markdown.
    """
    rows: list[list[object]] = [
        [f"`{definition.key}`", node.name, _flowable(node.kind, definition, node.id)]
        for definition in load_processes().values()
        for node in definition.nodes.values()
    ]
    mapping = table(["Process", "Nút", "Phần tử Flowable"], rows)
    return "\n\n".join(
        [
            "## 1. Kiến trúc",
            ARCHITECTURE,
            FLOWS,
            "### Ánh xạ simulator → Flowable",
            "Đọc trực tiếp từ `processes/*.bpmn20.xml` (cùng file sẽ import vào Flowable).",
            mapping,
        ]
    )


def _type_of(spec: dict[str, object]) -> str:
    """Kiểu JSON Schema gọn: hợp kiểu nối bằng ``|``, enum liệt kê giá trị."""
    if "enum" in spec and isinstance(spec["enum"], list):
        return "enum: " + ", ".join(str(value) for value in spec["enum"])
    kind = spec.get("type", "")
    return " | ".join(str(k) for k in kind) if isinstance(kind, list) else str(kind)


def data_schema(configs: Path, db: Path) -> str:
    """Mục 2: schema IR, scoring view, identity vault, stage key.

    Args:
        configs: Thư mục ``configs/``.
        db: DB chính (đọc một dòng scoring IR mẫu và cột vault).

    Returns:
        Markdown.
    """
    schema = json.loads((configs / "ir_schema.json").read_text(encoding="utf-8"))
    properties = schema.get("properties", {})
    ir_rows = [[f"`{name}`", _type_of(spec)] for name, spec in properties.items()]
    parts = [
        "## 2. Dữ liệu và schema",
        "### IR thô (`configs/ir_schema.json`)",
        table(["Trường", "Kiểu"], ir_rows),
    ]
    if db.is_file():
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            sample = conn.execute("SELECT ir_json FROM ir_scoring LIMIT 1").fetchone()
            vault = [row[1] for row in conn.execute("PRAGMA table_info(identity_vault)")]
            stages = conn.execute(
                "SELECT stage, COUNT(*) FROM stage_state GROUP BY stage"
            ).fetchall()
        finally:
            conn.close()
        if sample is not None:
            keys = ", ".join(f"`{key}`" for key in json.loads(sample[0]))
            parts += [
                "### Scoring view (`ir_scoring`)",
                f"Trường: {keys}. Không có trường danh tính.",
            ]
        parts += [
            "### Identity vault",
            "Cột: " + ", ".join(f"`{name}`" for name in vault) + ". Chỉ đọc qua endpoint có audit.",
            "### Stage key (`stage_state`)",
            table(["Bước", "Số dòng"], [[f"`{s}`", n] for s, n in stages]),
            "`text_key = H(content_hash, parser)`, "
            "`extract_key = H(text_key, model, prompt, schema, sampling, engine, mode)`, "
            "`norm_key = H(extract_key, alias, master, embedding, ngưỡng)`, "
            "`match_key = H(norm_key, jd_key, weights, matcher)`.",
        ]
    return "\n\n".join(parts)

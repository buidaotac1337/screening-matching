"""Mục 3 của bản thiết kế nháp: độ chính xác trích xuất, bake-off model, chất lượng matching."""

from __future__ import annotations

from benchmarks.report.md import Results, dig, num, table

BAKEOFF = "extraction/bakeoff.json"


def _arm_row(arm: object) -> list[object]:
    """Một dòng bake-off."""
    overall = dig(arm, "quality", "accuracy", "overall")
    return [
        dig(arm, "arm", "model"),
        num(arm, "speed", "cv_per_min"),
        num(arm, "speed", "output_tokens_per_cv"),
        num(overall, "skills", "f1"),
        num(overall, "learning", "f1"),
        num(overall, "degrees", "f1"),
        num(overall, "seniority_accuracy"),
        num(overall, "years_accuracy"),
        num(arm, "quality", "valid_rate"),
        num(arm, "quality", "truncation_rate"),
        num(arm, "quality", "ungrounded_cv_rate"),
        num(arm, "quality", "unmapped_rate"),
    ]


def _breakdown(arm: object, key: str) -> str:
    """Bảng F1 kỹ năng, cấp bậc và số năm theo ngôn ngữ, template hoặc loại nhiễu."""
    groups = dig(arm, "quality", "accuracy", key)
    if not isinstance(groups, dict):
        return ""
    rows = [
        [
            name,
            num(g, "docs"),
            num(g, "skills", "f1"),
            num(g, "degrees", "f1"),
            num(g, "seniority_accuracy"),
            num(g, "years_accuracy"),
        ]
        for name, g in sorted(groups.items())
    ]
    return table(
        [key.removeprefix("by_"), "CV", "F1 kỹ năng", "F1 bằng cấp", "Cấp bậc", "Số năm"], rows
    )


def extraction_quality(results: Results) -> str:
    """Mục 3.1–3.2: §5.1 và bake-off.

    Args:
        results: Kết quả đo.

    Returns:
        Markdown.
    """
    data = results.load(BAKEOFF)
    if data is None:
        return results.missing(BAKEOFF, "uv run poe bench-extract --suite bakeoff")
    arms = dig(data, "arms")
    arms = arms if isinstance(arms, list) else []
    headers = [
        "Model",
        "CV/phút",
        "Output tok/CV",
        "F1 kỹ năng",
        "F1 học thêm",
        "F1 bằng cấp",
        "Cấp bậc",
        "Số năm (±6 th)",
        "Hợp lệ",
        "Bị cắt",
        "CV có giá trị không căn cứ",
        "Unmapped",
    ]
    best = max(arms, key=lambda a: num(a, "quality", "accuracy", "overall", "skills", "f1") or 0.0)
    return "\n\n".join(
        [
            f"### 3.1 Bake-off model (lớp T, {dig(data, 'dev_cvs')} CV dev, np = "
            f"{dig(arms[0], 'arm', 'parallel') if arms else '–'}, grammar bật)",
            table(headers, [_arm_row(arm) for arm in arms]),
            f"### 3.2 Chi tiết theo nhóm (model `{dig(best, 'arm', 'model')}`)",
            _breakdown(best, "by_lang"),
            _breakdown(best, "by_template"),
            _breakdown(best, "by_noise"),
        ]
    )


def _quality_block(data: object, scope: str) -> list[str]:
    """Bảng NDCG/MAP/Recall của một phạm vi (cửa sổ hoặc toàn kho)."""
    block = dig(data, scope)
    if not isinstance(block, dict):
        return []
    metrics = ["ndcg@10", "ndcg@20", "map", "recall@50", "recall@100"]
    rows = [[name] + [num(block, name, m) for m in metrics] for name in ("heuristic", "bm25")]
    ablation = dig(block, "ablation")
    if isinstance(ablation, dict):
        rows += [
            [f"ablation: {name}"] + [num(v, m) for m in metrics] for name, v in ablation.items()
        ]
    t1 = dig(block, "t1")
    lines = [f"**{scope}** ({fmt_int(num(block, 'cvs'))} CV)", table(["Cách xếp", *metrics], rows)]
    if isinstance(t1, dict):
        lines.append(
            table(
                ["T1 recall@500", "@1000", "@2000", "Nhãn ≥2 bị rơi @2000", "ms/JD"],
                [
                    [
                        num(t1, "recall@500"),
                        num(t1, "recall@1000"),
                        num(t1, "recall@2000"),
                        num(t1, "dropped_relevant@2000"),
                        num(t1, "ms_per_jd"),
                    ]
                ],
            )
        )
    return lines


def fmt_int(value: float | None) -> str:
    """Số nguyên có dấu phân cách hoặc gạch ngang."""
    return "–" if value is None else f"{value:,.0f}"


def matching_quality(results: Results) -> str:
    """Mục 3.3: §5.3 trên IR oracle (lớp S) và IR trích xuất (lớp T).

    Args:
        results: Kết quả đo.

    Returns:
        Markdown.
    """
    parts = ["### 3.3 Chất lượng matching (§5.3)"]
    for layer, label in (("s", "IR oracle, lớp S"), ("t", "IR trích xuất, lớp T")):
        relative = f"matching/quality_{layer}.json"
        data = results.load(relative)
        parts.append(f"#### {label}")
        if data is None:
            parts.append(results.missing(relative, f"uv run poe bench-matching --suite {layer}"))
            continue
        parts.append(f"{dig(data, 'jds')} JD đang mở, trọng số `{dig(data, 'weights')}`.")
        for scope in ("window", "archive"):
            parts.extend(_quality_block(data, scope))
    return "\n\n".join(parts)

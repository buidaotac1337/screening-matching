"""Mục 4 của bản thiết kế nháp: throughput trích xuất, dự báo backfill, độ trễ, M–N, N–1, cache."""

from __future__ import annotations

import statistics
from pathlib import Path

from benchmarks.report.md import Results, dig, items, num, table

ABLATION = "extraction/ablation.json"
REPRO = "extraction/repro.json"
BAKEOFF = "extraction/bakeoff.json"
ASSIGN = "matching/assignment.json"
N1 = "matching/n1.json"
CACHE = "cache.json"
BPMN = "bpmn/e2e.json"


def extraction_throughput(results: Results) -> str:
    """Mục 4.1: ablation A0–A3 × số slot (§5.2) và tái lập (§5.9).

    Args:
        results: Kết quả đo.

    Returns:
        Markdown.
    """
    parts = ["### 4.1 Ablation trích xuất (§5.2)"]
    data = results.load(ABLATION)
    if data is None:
        parts.append(results.missing(ABLATION, "uv run poe bench-extract --suite ablation"))
    else:
        arms = dig(data, "arms")
        rows = [
            [
                dig(a, "arm", "label") or _label(a),
                dig(a, "arm", "parallel"),
                num(a, "speed", "cv_per_min"),
                num(a, "speed", "uncached_input_tokens_per_cv"),
                num(a, "speed", "prefill_ms_per_cv"),
                num(a, "speed", "output_tokens_per_cv"),
                num(a, "speed", "ttft_ms_p50"),
                num(a, "speed", "tpot_ms_mean"),
                num(a, "speed", "kv_hit_rate"),
                num(a, "quality", "valid_rate"),
                num(a, "quality", "accuracy", "overall", "skills", "f1"),
            ]
            for a in (arms if isinstance(arms, list) else [])
        ]
        headers = [
            "Arm",
            "np",
            "CV/phút",
            "Input chưa cache/CV",
            "Prefill ms/CV",
            "Output tok/CV",
            "TTFT p50 ms",
            "TPOT ms",
            "KV hit",
            "Hợp lệ",
            "F1 kỹ năng",
        ]
        parts.append(table(headers, rows))
    parts.append("### 4.2 Tái lập (§5.9)")
    repro = results.load(REPRO)
    if repro is None:
        parts.append(results.missing(REPRO, "uv run poe bench-extract --suite repro"))
    else:
        rows = [
            [mode, num(repro, mode, "identical_output_rate")] for mode in ("audit", "throughput")
        ]
        parts.append(f"Golden set {dig(repro, 'golden_cvs')} CV, mỗi chế độ chạy lặp lại.")
        parts.append(table(["Chế độ", "Tỷ lệ output trùng byte"], rows))
        parts.append(
            "Lệch ở chế độ throughput là hành vi đã biết (batching và prefix cache của llama.cpp "
            "không batch-invariant), không phải lỗi."
        )
    return "\n\n".join(parts)


def _label(arm: object) -> str:
    """Nhãn arm từ cấu hình."""
    grammar = "g" if dig(arm, "arm", "grammar") else "nog"
    cache = "c" if dig(arm, "arm", "cache_prompt") else "noc"
    return f"{dig(arm, 'arm', 'prompt')}-{grammar}-{cache}"


def best_rate(results: Results, model: str | None) -> tuple[float, str] | None:
    """R: CV/phút cao nhất đo được trên pipeline thật (ablation, rồi bake-off, rồi M0).

    Args:
        results: Kết quả đo.
        model: Model mặc định.

    Returns:
        (R, nguồn) hoặc ``None``.
    """
    for relative in (ABLATION, BAKEOFF):
        arms = dig(results.load(relative), "arms")
        rates = [
            num(a, "speed", "cv_per_min") or 0.0
            for a in (arms if isinstance(arms, list) else [])
            if dig(a, "arm", "grammar") and (model is None or dig(a, "arm", "model") == model)
        ]
        if rates:
            return max(rates), relative
    rate = num(results.load("capacity.json"), "recommendations", model or "", "cvs_per_min")
    return None if rate is None else (rate, "capacity.json")


def request_latency_s(results: Results, model: str) -> float | None:
    """Độ trễ một request trích xuất ở số slot của bake-off: TTFT p50 + output × TPOT.

    Args:
        results: Kết quả đo.
        model: Model mặc định.

    Returns:
        Giây, hoặc ``None`` nếu chưa có bake-off.
    """
    for arm in items(results.load(BAKEOFF), "arms"):
        if dig(arm, "arm", "model") != model:
            continue
        ttft, tpot = num(arm, "speed", "ttft_ms_p50"), num(arm, "speed", "tpot_ms_mean")
        out = num(arm, "speed", "output_tokens_per_cv")
        if ttft is not None and tpot is not None and out is not None:
            return (ttft + tpot * out) / 1000.0
    return None


def budget(results: Results, model: str | None) -> str:
    """Mục 4.3: bảng ngân sách §10.3 tính lại từ R đo được.

    Args:
        results: Kết quả đo.
        model: Model mặc định.

    Returns:
        Markdown.
    """
    capacity = results.load("capacity.json")
    found = best_rate(results, model)
    if capacity is None or found is None:
        return results.missing("capacity.json", "uv run poe bench-capacity")
    rate, source = found
    params = dig(capacity, "budget_params")
    window = (num(params, "window_months") or 0) * (num(params, "monthly_cvs") or 0)
    archive, daily = num(params, "archive_cvs") or 0, num(params, "daily_cvs") or 0
    lazy, jds = num(params, "lazy_cap_per_jd") or 0, num(params, "open_jds") or 0
    rows: list[list[object]] = [
        ["CV mới hằng ngày", f"{daily:.0f} / R", f"{daily / rate:.1f} phút"],
        ["Backfill cửa sổ T0", f"{window:,.0f} / R", f"{window / rate / 60:.1f} giờ"],
        ["Backfill toàn kho", f"{archive:,.0f} / R", f"{archive / rate / 60:.1f} giờ"],
        ["Shortlist đầy đủ khi mở 1 JD", f"min(u, {lazy:.0f}) / R", f"≤ {lazy / rate:.1f} phút"],
        [
            f"Mở {jds:.0f} JD cùng lúc",
            f"{jds:.0f} × {lazy:.0f} / R",
            f"≤ {jds * lazy / rate / 60:.1f} giờ",
        ],
    ]
    fits = [
        r for r in items(capacity, "throughput") if dig(r, "fits") and dig(r, "model_id") == model
    ]
    max_np = max((num(r, "parallel") or 0 for r in fits), default=None)
    rows.append(["Số slot tối đa vừa VRAM (đo M0)", "VRAM - trọng số - dự phòng", max_np])
    return "\n\n".join(
        [
            f"### 4.3 Ngân sách (§10.3) với R = {rate:.1f} CV/phút (nguồn: `{source}`)",
            table(["Đại lượng", "Công thức", "Giá trị"], rows),
        ]
    )


def online_latency(results: Results) -> str:
    """Mục 4.4: §5.4, trung vị qua các lần lặp của từng mức tải.

    Args:
        results: Kết quả đo.

    Returns:
        Markdown.
    """
    folder = results.root / "load"
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not files:
        return "### 4.4 Độ trễ online (§5.4)\n\n" + results.missing(
            "load/*.json", "uv run poe load-search"
        )
    parts = [
        "### 4.4 Độ trễ online (§5.4)",
        "Open-loop, latency tính từ thời điểm theo lịch; trung vị của các lần lặp.",
    ]
    for path in files:
        data = results.load(f"load/{path.name}")
        parts.append(
            f"**{dig(data, 'label')}** (lõi bộ sinh tải: {dig(data, 'loadgen_cpus')}, "
            f"server: {dig(data, 'server')})"
        )
        parts.append(_latency_table(dig(data, "runs")))
    return "\n\n".join(parts)


def _latency_table(runs: object) -> str:
    """Bảng p50/p95/p99 theo mức RPS."""
    by_rate: dict[float, list[object]] = {}
    for run in runs if isinstance(runs, list) else []:
        by_rate.setdefault(num(run, "rate") or 0.0, []).append(run)
    rows: list[list[object]] = []
    for rate, group_runs in sorted(by_rate.items()):

        def med(*keys: str, group: list[object] = group_runs) -> float | None:
            values = [v for v in (num(i, *keys) for i in group) if v is not None]
            return statistics.median(values) if values else None

        rows.append(
            [
                rate,
                med("achieved_rps"),
                med("requests"),
                med("overall", "e2e_p50"),
                med("overall", "e2e_p95"),
                med("overall", "e2e_p99"),
                med("overall", "db_p99"),
                med("overall", "server_p99"),
                med("errors"),
            ]
        )
    return table(
        ["RPS", "Đạt", "Request", "p50 ms", "p95 ms", "p99 ms", "DB p99", "Server p99", "Lỗi"], rows
    )


def batch_and_ingest(results: Results, root: Path) -> str:
    """Mục 4.5–4.8: M–N, N–1, cache, BPMN end-to-end.

    Args:
        results: Kết quả đo.
        root: Gốc repo (không dùng, giữ chữ ký thống nhất).

    Returns:
        Markdown.
    """
    del root
    parts = ["### 4.5 M–N (§5.5)"]
    data = results.load(ASSIGN)
    if data is None:
        parts.append(results.missing(ASSIGN, "uv run poe bench-assign"))
    else:
        rows = []
        for cell in items(data, "grid"):
            solvers = {dig(s, "solver"): s for s in items(cell, "solvers")}
            rows.append(
                [
                    dig(cell, "jds"),
                    dig(cell, "candidates_per_jd"),
                    dig(cell, "cap"),
                    dig(cell, "edges"),
                    *(num(solvers.get(n), "wall_ms") for n in ("min_cost_flow", "lsa", "cp_sat")),
                    max((abs(num(s, "diff_vs_mcf") or 0) for s in solvers.values()), default=None),
                ]
            )
        parts.append(
            table(
                [
                    "JD",
                    "Ứng viên/JD",
                    "cap",
                    "Cạnh",
                    "MCF ms",
                    "LSA ms",
                    "CP-SAT ms",
                    "Lệch tổng điểm",
                ],
                rows,
            )
        )
    for title, relative, command in (
        ("4.6 N–1 (§5.6)", N1, "uv run poe bench-n1"),
        ("4.7 Cache (§5.7)", CACHE, "uv run poe bench-cache"),
        ("4.8 BPMN end-to-end (M5)", BPMN, "uv run poe bpmn"),
    ):
        parts.append(f"### {title}")
        body = results.load(relative)
        parts.append(results.missing(relative, command) if body is None else _flat(body))
    return "\n\n".join(parts)


def _flat(data: object, prefix: str = "") -> str:
    """Bảng khóa → giá trị cho kết quả dạng cây nhỏ."""
    rows: list[list[object]] = []

    def walk(node: object, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key != "host":
                    walk(value, f"{path}.{key}" if path else str(key))
        elif not isinstance(node, list):
            rows.append([f"`{path}`", node])

    walk(data, prefix)
    return table(["Số đo", "Giá trị"], rows)

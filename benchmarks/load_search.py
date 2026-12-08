"""Bộ sinh tải open-loop cho search API (SPEC §5.4).

Request phát theo lịch cố định (khoảng cách Poisson có seed, tốc độ không đổi), không chờ request
trước xong. Latency đo từ **thời điểm theo lịch** tới khi nhận xong phản hồi, nên khi server chậm
thì độ trễ hàng đợi được tính đủ (chống coordinated omission). Warm-up bị loại khỏi kết quả.
Chạy trên nhóm lõi CPU riêng (``--cpus``) để không tranh lõi với server.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import random
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import httpx
import psutil

from benchmarks.capacity.stats import percentile
from screening_matching.config.paths import find_repo_root

LOG: Final = logging.getLogger(__name__)

# (nhãn, trọng số, đường dẫn mẫu); {jd}/{cv} được thay bằng mã ngẫu nhiên có seed.
MIX: Final = (
    ("1n_k10", 30, "/jds/{jd}/candidates?k=10"),
    ("1n_k50", 15, "/jds/{jd}/candidates?k=50"),
    ("1n_k100", 10, "/jds/{jd}/candidates?k=100"),
    ("1n_k10_filter", 15, "/jds/{jd}/candidates?k=10&location_ok=true&all_must=true"),
    ("1n_k50_filter", 10, "/jds/{jd}/candidates?k=50&location_ok=true&all_must=true"),
    ("n1_k10", 20, "/cvs/{cv}/jobs?k=10"),
)
PERCENTILES: Final = (50, 95, 99)


@dataclass(slots=True)
class Sample:
    """Một request đã hoàn tất.

    Attributes:
        kind: Nhãn loại request.
        scheduled: Thời điểm theo lịch (giây, tính từ lúc bắt đầu).
        latency_ms: Từ lịch tới khi nhận xong.
        send_lag_ms: Trễ giữa lịch và lúc thật sự gửi (bộ sinh tải quá tải nếu lớn).
        db_ms: Thời gian DB server báo.
        server_ms: Tổng thời gian server báo.
        ok: Mã 2xx.
    """

    kind: str
    scheduled: float
    latency_ms: float
    send_lag_ms: float
    db_ms: float
    server_ms: float
    ok: bool


@dataclass(frozen=True, slots=True)
class LoadPlan:
    """Một mức tải.

    Attributes:
        rate: Số request mỗi giây.
        duration_s: Thời gian đo (sau warm-up).
        warmup_s: Thời gian warm-up (loại khỏi kết quả).
        seed: Seed cho khoảng cách và chọn request.
    """

    rate: float
    duration_s: float
    warmup_s: float
    seed: int


@dataclass(slots=True)
class Targets:
    """Mã JD và CV để điền vào đường dẫn.

    Attributes:
        jds: Mã JD đang mở.
        cvs: Mã CV có IR.
        kinds: Hỗn hợp request (nhãn, trọng số, đường dẫn mẫu).
    """

    jds: list[str]
    cvs: list[str]
    kinds: list[tuple[str, int, str]] = field(default_factory=lambda: list(MIX))


def schedule(plan: LoadPlan, targets: Targets) -> list[tuple[float, str, str]]:
    """Lịch phát request: (thời điểm, nhãn, đường dẫn).

    Args:
        plan: Mức tải.
        targets: Mã để điền.

    Returns:
        Lịch theo thời gian tăng dần.
    """
    rng = random.Random(plan.seed)  # noqa: S311 — lịch tải có seed, không dùng cho mật mã
    weights = [w for _, w, _ in targets.kinds]
    events: list[tuple[float, str, str]] = []
    now = 0.0
    end = plan.warmup_s + plan.duration_s
    while True:
        now += rng.expovariate(plan.rate)
        if now >= end:
            return events
        kind, _, template = rng.choices(targets.kinds, weights)[0]
        path = template.format(jd=rng.choice(targets.jds), cv=rng.choice(targets.cvs))
        events.append((now, kind, path))


async def run_level(base_url: str, plan: LoadPlan, targets: Targets) -> list[Sample]:
    """Phát một mức tải và thu mẫu (gồm cả warm-up; lọc sau).

    Args:
        base_url: Địa chỉ API.
        plan: Mức tải.
        targets: Mã để điền.

    Returns:
        Mẫu của mọi request đã hoàn tất.
    """
    events = schedule(plan, targets)
    samples: list[Sample] = []
    limits = httpx.Limits(max_connections=2000, max_keepalive_connections=2000)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=30.0) as client:
        start = time.perf_counter()

        async def fire(at: float, kind: str, path: str) -> None:
            sent = time.perf_counter() - start
            ok, db_ms, server_ms = False, 0.0, 0.0
            try:
                response = await client.get(path)
                ok = response.is_success
                db_ms = float(response.headers.get("X-DB-Time-Ms", 0))
                server_ms = float(response.headers.get("X-Total-Time-Ms", 0))
            except httpx.HTTPError:
                ok = False
            done = time.perf_counter() - start
            samples.append(
                Sample(kind, at, (done - at) * 1000, (sent - at) * 1000, db_ms, server_ms, ok)
            )

        tasks: list[asyncio.Task[None]] = []
        for at, kind, path in events:
            delay = at - (time.perf_counter() - start)
            if delay > 0:
                await asyncio.sleep(delay)
            tasks.append(asyncio.create_task(fire(at, kind, path)))
        await asyncio.gather(*tasks)
    return samples


def summarize(samples: list[Sample], plan: LoadPlan) -> dict[str, object]:
    """Phân vị latency tổng và theo loại, sau khi bỏ warm-up.

    Args:
        samples: Mẫu.
        plan: Mức tải.

    Returns:
        Kết quả một lần chạy.
    """
    kept = [s for s in samples if s.scheduled >= plan.warmup_s]
    by_kind: dict[str, list[Sample]] = {}
    for sample in kept:
        by_kind.setdefault(sample.kind, []).append(sample)
    return {
        "rate": plan.rate,
        "requests": len(kept),
        "achieved_rps": round(len(kept) / plan.duration_s, 1),
        "errors": sum(1 for s in kept if not s.ok),
        "overall": _percentiles(kept),
        "send_lag_ms_p99": round(percentile([s.send_lag_ms for s in kept], 99), 2),
        "by_kind": {kind: _percentiles(items) for kind, items in sorted(by_kind.items())},
    }


def _percentiles(items: list[Sample]) -> dict[str, float]:
    """p50/p95/p99 của latency end-to-end, thời gian server và thời gian DB."""
    out: dict[str, float] = {"n": float(len(items))}
    for name, values in (
        ("e2e", [s.latency_ms for s in items]),
        ("server", [s.server_ms for s in items]),
        ("db", [s.db_ms for s in items]),
    ):
        for q in PERCENTILES:
            out[f"{name}_p{q}"] = round(percentile(values, q), 3)
    return out


def pin_cpus(spec: str) -> list[int]:
    """Ghim tiến trình hiện tại vào nhóm lõi (``0-3,8``).

    Args:
        spec: Chuỗi lõi, rỗng = không ghim.

    Returns:
        Các lõi đã ghim.
    """
    cpus: list[int] = []
    for part in filter(None, spec.split(",")):
        low, _, high = part.partition("-")
        cpus.extend(range(int(low), int(high or low) + 1))
    if cpus:
        psutil.Process().cpu_affinity(cpus)
    return cpus


def parse_args() -> argparse.Namespace:
    """Tham số dòng lệnh.

    Returns:
        Tham số.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--db", default="data/mock_db.sqlite", help="Để lấy mã JD/CV")
    parser.add_argument("--rates", default="100,200,400,800")
    parser.add_argument("--duration", type=float, default=60.0)
    parser.add_argument("--warmup", type=float, default=10.0)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261209)
    parser.add_argument("--cpus", default="", help="Lõi của bộ sinh tải, ví dụ 12-23")
    parser.add_argument("--label", default="default", help="Tên tệp kết quả")
    return parser.parse_args()


def load_targets(db: Path) -> Targets:
    """Mã JD đang mở và CV có IR (đọc trực tiếp, chỉ đọc).

    Args:
        db: File DB.

    Returns:
        Mã để điền đường dẫn.
    """
    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        jds = [row[0] for row in conn.execute("SELECT jd_id FROM jd_requirements ORDER BY jd_id")]
        cvs = [row[0] for row in conn.execute("SELECT doc_id FROM ir_scoring ORDER BY doc_id")]
    finally:
        conn.close()
    return Targets(jds, cvs)


def main() -> None:
    """Quét các mức RPS, mỗi mức lặp ``--repeats`` lần, ghi JSON kết quả."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = parse_args()
    cpus = pin_cpus(args.cpus)
    repo = find_repo_root()
    targets = load_targets(repo.root / args.db)
    runs: list[dict[str, object]] = []
    for rate in (float(r) for r in args.rates.split(",")):
        for repeat in range(args.repeats):
            plan = LoadPlan(rate, args.duration, args.warmup, args.seed + repeat)
            result = summarize(asyncio.run(run_level(args.url, plan, targets)), plan)
            result["repeat"] = repeat
            runs.append(result)
            LOG.info("rate %s lần %d: %s", rate, repeat, result["overall"])
    out = repo.root / "benchmarks" / "results" / "load" / f"{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"label": args.label, "url": args.url, "loadgen_cpus": cpus, "runs": runs}
    out.write_bytes(json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
    LOG.info("ghi %s", out)


if __name__ == "__main__":
    main()

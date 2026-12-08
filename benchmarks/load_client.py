"""Phần phát request của bộ sinh tải open-loop (SPEC §5.4): đúng giờ và chia nhiều tiến trình.

Hai điều làm méo phép đo nếu bỏ qua:

* ``asyncio.sleep`` trên Windows thức dậy theo nhịp đồng hồ hệ thống (~15,6 ms), nên request bị
  gửi trễ so với lịch và latency đo từ lịch bị đội lên bởi chính bộ sinh tải. Ở đây ngủ thô tới
  gần hạn rồi nhường vòng lặp (``sleep(0)``) cho tới đúng giờ.
* Một tiến trình asyncio + httpx bão hòa một lõi trước khi server bão hòa. Lịch được chia vòng tròn
  cho nhiều tiến trình; mọi tiến trình dùng chung mốc ``perf_counter`` (đồng hồ toàn hệ thống trên
  Windows và Linux) nên thời điểm theo lịch vẫn đúng như lịch gốc.
"""

from __future__ import annotations

import asyncio
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Final

import httpx

# Lớn hơn một nhịp đồng hồ Windows (15,6 ms): phần còn lại chờ bằng cách nhường vòng lặp.
SPIN_S: Final = 0.02
# Thời gian để mọi tiến trình con nhận lịch và mở client trước mốc bắt đầu.
START_MARGIN_S: Final = 1.5
CONNECTIONS_PER_PROC: Final = 256

Event = tuple[float, str, str]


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


async def wait_until(deadline: float) -> None:
    """Chờ tới mốc ``perf_counter`` với sai số dưới mili giây.

    Args:
        deadline: Mốc ``time.perf_counter()``.
    """
    delay = deadline - time.perf_counter()
    if delay > SPIN_S:
        await asyncio.sleep(delay - SPIN_S)
    while time.perf_counter() < deadline:  # noqa: ASYNC110 — chờ bận có chủ đích, Event cũng thức theo nhịp 15,6 ms
        await asyncio.sleep(0)


async def fire_shard(base_url: str, events: list[Event], start: float) -> list[Sample]:
    """Phát một phần lịch, mốc 0 của lịch là ``start``.

    Args:
        base_url: Địa chỉ API.
        events: (thời điểm, nhãn, đường dẫn) tăng dần.
        start: Mốc ``perf_counter`` ứng với thời điểm 0.

    Returns:
        Mẫu của mọi request đã hoàn tất.
    """
    samples: list[Sample] = []
    limits = httpx.Limits(
        max_connections=CONNECTIONS_PER_PROC, max_keepalive_connections=CONNECTIONS_PER_PROC
    )
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=30.0) as client:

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
            await wait_until(start + at)
            tasks.append(asyncio.create_task(fire(at, kind, path)))
        await asyncio.gather(*tasks)
    return samples


def run_shard(base_url: str, events: list[Event], start: float) -> list[Sample]:
    """Điểm vào của tiến trình con.

    Args:
        base_url: Địa chỉ API.
        events: Phần lịch của tiến trình này.
        start: Mốc ``perf_counter`` chung.

    Returns:
        Mẫu.
    """
    return asyncio.run(fire_shard(base_url, events, start))


def split(events: list[Event], parts: int) -> list[list[Event]]:
    """Chia lịch vòng tròn, mỗi phần vẫn tăng dần theo thời điểm.

    Args:
        events: Lịch đầy đủ.
        parts: Số phần.

    Returns:
        Các phần không rỗng.
    """
    return [shard for shard in (events[i::parts] for i in range(parts)) if shard]


def run_parallel(
    pool: ProcessPoolExecutor, base_url: str, events: list[Event], procs: int
) -> list[Sample]:
    """Phát lịch trên ``procs`` tiến trình với cùng mốc bắt đầu.

    Args:
        pool: Pool đã khởi động sẵn (tránh tính thời gian spawn vào lịch).
        base_url: Địa chỉ API.
        events: Lịch đầy đủ.
        procs: Số tiến trình.

    Returns:
        Mẫu của mọi tiến trình.
    """
    start = time.perf_counter() + START_MARGIN_S
    futures = [pool.submit(run_shard, base_url, shard, start) for shard in split(events, procs)]
    return [sample for future in futures for sample in future.result()]


def warm_pool(pool: ProcessPoolExecutor, procs: int) -> None:
    """Khởi động đủ tiến trình con và nạp module trước khi đo.

    Args:
        pool: Pool.
        procs: Số tiến trình.
    """
    list(pool.map(time.sleep, [0.2] * procs))

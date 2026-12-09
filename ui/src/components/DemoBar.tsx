/** Thanh điều khiển demo: chạy kịch bản, tua/dừng đồng hồ, nhãn "replay". */

import { type ReactNode, useState } from "react";
import { postJson } from "../api/client";
import type { DemoStatus } from "../api/types";
import { useEvents } from "../lib/events";
import { fmtDuration, fmtSimTime } from "../lib/format";
import { useJson } from "../lib/useJson";

const SPEEDS: readonly [number, string][] = [
  [60, "1 phút/giây"],
  [288, "1 ngày = 5 phút"],
  [1440, "1 ngày = 1 phút"],
];
const DAY_S = 86_400;

/**
 * Thanh demo; ẩn khi API không chạy ở chế độ demo.
 * @returns Phần tử.
 */
export function DemoBar(): ReactNode {
  const { version, connected } = useEvents();
  const [tick, setTick] = useState(0);
  const status = useJson<DemoStatus>("/demo/status", `${version}-${tick}`);
  const [busy, setBusy] = useState(false);
  if (status.error) {
    return <div className="demo-bar muted">Không ở chế độ demo (chạy `uv run poe demo`).</div>;
  }
  const s = status.data;
  const act = (path: string, body: unknown = {}): void => {
    setBusy(true);
    postJson<DemoStatus>(path, body)
      .then(() => setTick((n) => n + 1))
      .finally(() => setBusy(false));
  };
  const nextTimer = s ? DAY_S - (s.elapsed_s % DAY_S) : 0;
  return (
    <div className="demo-bar">
      {s?.mode === "replay" && (
        <span className="replay" title="IR dựng sẵn từ ground truth, không gọi GPU">
          REPLAY
        </span>
      )}
      <span title="Giờ mô phỏng">🕒 {fmtSimTime(s?.sim_time)}</span>
      <span className="muted">đã chạy {fmtDuration(s?.elapsed_s ?? 0)}</span>
      <span className="muted">
        kịch bản {s?.actions_applied ?? 0}/{s?.actions_total ?? 0}
      </span>
      {!s?.started ? (
        <button
          type="button"
          className="primary"
          disabled={busy}
          onClick={() => act("/demo/scenario")}
        >
          ▶ Chạy "Một ngày làm việc"
        </button>
      ) : (
        <button
          type="button"
          disabled={busy}
          onClick={() => act("/demo/clock", { paused: !s.paused })}
        >
          {s.paused ? "▶ Tiếp tục" : "⏸ Tạm dừng"}
        </button>
      )}
      <select
        value={s?.speed ?? 288}
        onChange={(event) => act("/demo/clock", { speed: Number(event.target.value) })}
      >
        {SPEEDS.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
      <button
        type="button"
        disabled={busy || !s?.started}
        title="Nhảy tới mốc timer phân bổ M–N kế tiếp"
        onClick={() => act("/demo/clock", { jump_s: Math.max(nextTimer - 60, 0) })}
      >
        ⏭ Tới timer M–N
      </button>
      <span className={connected ? "ok" : "warn"}>{connected ? "SSE ●" : "SSE ○"}</span>
    </div>
  );
}

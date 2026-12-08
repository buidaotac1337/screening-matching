/** Màn 6 "Vận hành": 3 hàng đợi ưu tiên, throughput, ETA backfill, cache, p95 API, bias, manifest. */

import type { EChartsOption } from "echarts";
import { type ReactNode, useEffect, useMemo, useState } from "react";
import { postJson } from "../api/client";
import type { DemoStatus, OpsMetrics } from "../api/types";
import { EChart } from "../components/EChart";
import { useEvents } from "../lib/events";
import { fmtMs, fmtNumber, fmtSimTime } from "../lib/format";
import { useJson } from "../lib/useJson";

const QUEUES = ["cv-extract-new", "cv-extract-lazy", "cv-extract-backfill"] as const;
const HISTORY = 120;
const REFRESH_MS = 2000;

interface Sample {
  t: string;
  depth: Record<string, number>;
}

function depth(metrics: OpsMetrics, topic: string): number {
  const counts = metrics.queues?.topics[topic] ?? {};
  return (counts.pending ?? 0) + (counts.locked ?? 0);
}

function historyOption(samples: Sample[]): EChartsOption {
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 0 },
    grid: { left: 40, right: 10, top: 30, bottom: 30 },
    xAxis: { type: "category", data: samples.map((s) => fmtSimTime(s.t)) },
    yAxis: { type: "value", minInterval: 1 },
    series: QUEUES.map((topic) => ({
      name: topic,
      type: "line",
      showSymbol: false,
      data: samples.map((s) => s.depth[topic] ?? 0),
    })),
  };
}

function Stat(props: { label: string; value: string; hint?: string }): ReactNode {
  return (
    <div className="stat" title={props.hint}>
      <div className="muted">{props.label}</div>
      <div className="value">{props.value}</div>
    </div>
  );
}

/**
 * Màn Vận hành.
 * @returns Phần tử.
 */
export function OpsScreen(): ReactNode {
  const { version } = useEvents();
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTick((n) => n + 1), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, []);
  const metrics = useJson<OpsMetrics>("/ops/metrics", `${version}-${tick}`);
  const demo = useJson<DemoStatus>("/demo/status", version);
  const [samples, setSamples] = useState<Sample[]>([]);
  const m = metrics.data;
  useEffect(() => {
    if (!m?.queues) {
      return;
    }
    const sample = {
      t: m.queues.sim_time,
      depth: Object.fromEntries(QUEUES.map((q) => [q, depth(m, q)])),
    };
    setSamples((old) => [...old, sample].slice(-HISTORY));
  }, [m]);
  const option = useMemo(() => historyOption(samples), [samples]);
  if (!m) {
    return <p className="muted">Đang tải…</p>;
  }
  const rescore = demo.data?.rescore;
  return (
    <section>
      <div className="stats">
        {QUEUES.map((q) => (
          <Stat key={q} label={`Hàng ${q}`} value={fmtNumber(depth(m, q))} />
        ))}
        <Stat label="Trích xuất / phút mô phỏng" value={fmtNumber(m.queues?.extract_per_sim_min)} />
        <Stat
          label="LLM thật: CV/phút · tok/s"
          value={`${fmtNumber(m.llm.cv_per_min)} · ${fmtNumber(m.llm.output_tok_per_s)}`}
        />
        <Stat
          label="ETA backfill (§10.3)"
          value={m.backfill.eta_h === null ? "–" : `${fmtNumber(m.backfill.eta_h)} giờ`}
          hint={`${fmtNumber(m.backfill.cvs_without_ir)} CV chưa có IR, R = ${m.backfill.rate_cv_per_min} CV/phút`}
        />
        <Stat label="API p50 · p95" value={`${fmtMs(m.api.p50_ms)} · ${fmtMs(m.api.p95_ms)}`} />
        <Stat label="Cache: lazy đang chờ" value={fmtNumber(m.cache.lazy_pending)} />
        <Stat label="GPU nhiệt độ / xung" value="–" hint={m.gpu.note} />
        <Stat label="manifest_hash" value={(m.manifest_hash ?? "–").slice(0, 12)} />
      </div>
      <div className="grid two">
        <div className="card">
          <h3>Độ sâu 3 hàng đợi ưu tiên (backfill chỉ chạy khi hai hàng trên rỗng)</h3>
          <EChart option={option} height={240} />
        </div>
        <div className="card">
          <h3>Dead-letter</h3>
          {(m.queues?.dead_letter ?? []).length === 0 && <p className="muted">Trống.</p>}
          <ul>
            {(m.queues?.dead_letter ?? []).map((job) => (
              <li key={job.job_id}>
                {job.job_id} · {job.topic} · {job.business_key} ·{" "}
                <span className="warn">{job.error}</span>{" "}
                <button
                  type="button"
                  onClick={() =>
                    postJson(`/ops/dead-letter/${job.job_id}/retry`).then(metrics.reload)
                  }
                >
                  Chạy lại
                </button>
              </li>
            ))}
          </ul>
          <h3>Đổi trọng số (bước 5)</h3>
          {rescore ? (
            <p>
              Chấm lại T2 cho {rescore.jds} JD trong {fmtMs(rescore.rescore_ms)}; job trích xuất tạo
              thêm: <b>{rescore.extraction_jobs_added}</b> (kỳ vọng 0: chỉ T2 chạy lại).
            </p>
          ) : (
            <p className="muted">Chưa tới bước đổi trọng số.</p>
          )}
          <h3>Bias test mới nhất</h3>
          <code>{m.bias ? JSON.stringify(m.bias) : "chưa chạy (uv run poe bias-test)"}</code>
        </div>
      </div>
    </section>
  );
}

/**
 * Màn 4 "Phân bổ M–N": thanh trượt tham số, chọn solver, Sankey CV→JD, so sánh solver.
 * Bật "tối thiểu mỗi JD" thì chỉ CP-SAT giải được, nên màn khóa solver về CP-SAT.
 */

import type { EChartsOption } from "echarts";
import { type ReactNode, useMemo, useState } from "react";
import { getJson, postJson } from "../api/client";
import type { AssignmentJob } from "../api/types";
import { EChart } from "../components/EChart";
import { fmtMs, fmtNumber, fmtScore } from "../lib/format";
import { sankeyData, totalScore } from "../lib/sankey";

const SOLVERS = ["min_cost_flow", "lsa", "cp_sat"] as const;
const POLL_MS = 300;

interface Params {
  cap: number;
  maxJobs: number;
  minScore: number;
  minPerJd: number;
}

async function solve(solver: string, params: Params): Promise<AssignmentJob> {
  const started = await postJson<AssignmentJob>("/assignments", {
    solver,
    cap: params.cap,
    max_jobs_per_cv: params.maxJobs,
    min_score: params.minScore,
    min_per_jd: params.minPerJd,
  });
  // Chỉ hỏi lại job vừa gửi cho tới khi xong (vài trăm ms), không phải polling nền.
  for (;;) {
    const job = await getJson<AssignmentJob>(`/assignments/${started.batch_id}`);
    if (job.status !== "running") {
      return job;
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
}

function sankeyOption(job: AssignmentJob): EChartsOption {
  const data = sankeyData(job.pairs ?? []);
  return {
    tooltip: { trigger: "item" },
    series: [
      {
        type: "sankey",
        data: data.nodes,
        links: data.links,
        nodeAlign: "justify",
        emphasis: { focus: "adjacency" },
        label: { fontSize: 10 },
      },
    ],
  };
}

/**
 * Màn Phân bổ M–N.
 * @returns Phần tử.
 */
export function AssignmentScreen(): ReactNode {
  const [params, setParams] = useState<Params>({ cap: 3, maxJobs: 1, minScore: 0.3, minPerJd: 0 });
  const [solver, setSolver] = useState<string>("min_cost_flow");
  const [results, setResults] = useState<AssignmentJob[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = (solvers: readonly string[]): void => {
    setBusy(true);
    setError(null);
    (async () => {
      const out: AssignmentJob[] = [];
      for (const name of solvers) {
        out.push(await solve(name, params));
      }
      setResults(out);
      const failed = out.find((job) => job.status === "failed");
      if (failed) {
        setError(failed.error ?? "đợt phân bổ thất bại");
      }
    })()
      .catch((reason: unknown) => setError(String(reason)))
      .finally(() => setBusy(false));
  };
  const constrained = params.minPerJd > 0;
  const active = constrained ? "cp_sat" : solver;
  const first = results.find((job) => job.status === "done");
  const option = useMemo(() => (first ? sankeyOption(first) : null), [first]);
  const slider = (
    label: string,
    key: keyof Params,
    min: number,
    max: number,
    step: number,
  ): ReactNode => (
    <label className="slider">
      {label}: <b>{params[key]}</b>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={params[key]}
        onChange={(event) => {
          const next = { ...params, [key]: Number(event.target.value) };
          // Mức tối thiểu không vượt sức chứa, giống cách backend kẹp lại.
          setParams({ ...next, minPerJd: Math.min(next.minPerJd, next.cap) });
        }}
      />
    </label>
  );
  return (
    <section>
      <div className="toolbar">
        {slider("cap mỗi JD", "cap", 1, 20, 1)}
        {slider("Số JD tối đa / CV", "maxJobs", 1, 5, 1)}
        {slider("Ngưỡng điểm", "minScore", 0, 0.9, 0.05)}
        {slider("Tối thiểu mỗi JD", "minPerJd", 0, params.cap, 1)}
        <select
          value={active}
          disabled={constrained}
          title={constrained ? "Ràng buộc tối thiểu mỗi JD chỉ CP-SAT giải được" : undefined}
          onChange={(event) => setSolver(event.target.value)}
        >
          {SOLVERS.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
        <button type="button" className="primary" disabled={busy} onClick={() => run([active])}>
          Giải
        </button>
        <button type="button" disabled={busy || constrained} onClick={() => run(SOLVERS)}>
          So sánh 3 solver
        </button>
        {busy && <span className="muted">đang giải…</span>}
        {error && <span className="warn">{error}</span>}
      </div>
      <div className="card">
        <h3>Kết quả</h3>
        <table>
          <thead>
            <tr>
              <th>Solver</th>
              <th>Cặp</th>
              <th>Tổng điểm</th>
              <th>Thời gian giải</th>
              <th>Gap</th>
              <th>Lệch so với solver đầu</th>
            </tr>
          </thead>
          <tbody>
            {results.map((job) => (
              <tr key={job.batch_id}>
                <td>{job.solver}</td>
                <td>{fmtNumber(job.assigned)}</td>
                <td>{fmtScore(totalScore(job.pairs ?? []))}</td>
                <td>{fmtMs(job.wall_ms)}</td>
                <td>{job.gap ?? "–"}</td>
                <td>
                  {first
                    ? fmtScore(totalScore(job.pairs ?? []) - totalScore(first.pairs ?? []))
                    : "–"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {option && (
        <div className="card">
          <h3>Sankey CV → JD ({first?.solver}, tối đa 12 JD nhiều ứng viên nhất)</h3>
          <EChart option={option} height={520} />
        </div>
      )}
    </section>
  );
}

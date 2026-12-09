/** Màn 3 "JD → ứng viên": phễu T0→T3, shortlist cập nhật khi lazy xong, công tắc danh tính. */

import type { EChartsOption } from "echarts";
import { type ReactNode, useMemo, useState } from "react";
import type { Candidates, DemoStatus, FunnelProfile, Identity, JdSummary } from "../api/types";
import { EChart } from "../components/EChart";
import { useEvents } from "../lib/events";
import { fmtMs, fmtNumber, fmtScore } from "../lib/format";
import { useJson } from "../lib/useJson";

function funnelOption(profile: FunnelProfile): EChartsOption {
  return {
    tooltip: { trigger: "axis" },
    grid: { left: 140, right: 120, top: 10, bottom: 20 },
    xAxis: { type: "log", name: "CV" },
    yAxis: {
      type: "category",
      inverse: true,
      data: profile.tiers.map((t) => `${t.tier} ${t.label}`),
    },
    series: [
      {
        type: "bar",
        data: profile.tiers.map((t) => Math.max(t.count, 1)),
        label: {
          show: true,
          position: "right",
          formatter: (p) => {
            const tier = profile.tiers[p.dataIndex];
            return tier ? `${fmtNumber(tier.count)} · ${fmtMs(tier.ms)}` : "";
          },
        },
      },
    ],
  };
}

/**
 * Màn JD → ứng viên.
 * @returns Phần tử.
 */
export function ShortlistScreen(): ReactNode {
  const { version } = useEvents();
  const jds = useJson<JdSummary[]>("/jds", version);
  const demo = useJson<DemoStatus>("/demo/status");
  const [picked, setPicked] = useState<string | null>(null);
  const [reveal, setReveal] = useState(false);
  const jdId = picked ?? demo.data?.plan.jd_id ?? jds.data?.[0]?.jd_id ?? null;
  const funnel = useJson<FunnelProfile>(jdId ? `/jds/${jdId}/funnel` : null, version);
  const list = useJson<Candidates>(jdId ? `/jds/${jdId}/candidates?k=50&detail=1` : null, version);
  const ids = useJson<{ items: { cv_id: string; identity: Identity | null }[] }>(
    reveal && jdId ? `/jds/${jdId}/candidates/identity?k=50` : null,
    `${version}-${jdId}`,
  );
  const names = new Map((ids.data?.items ?? []).map((item) => [item.cv_id, item.identity]));
  const option = useMemo(() => (funnel.data ? funnelOption(funnel.data) : null), [funnel.data]);
  const jd = jds.data?.find((item) => item.jd_id === jdId);
  return (
    <section>
      <div className="toolbar">
        <label>
          JD{" "}
          <select value={jdId ?? ""} onChange={(event) => setPicked(event.target.value)}>
            {(jds.data ?? []).map((item) => (
              <option key={item.jd_id} value={item.jd_id}>
                {item.jd_id} – {item.title} ({item.topk_rows} dòng top-K)
              </option>
            ))}
          </select>
        </label>
        <label title="Mô phỏng quyền recruiter; mỗi lần mở được ghi audit_log">
          <input
            type="checkbox"
            checked={reveal}
            onChange={(event) => setReveal(event.target.checked)}
          />{" "}
          Hiện danh tính (ghi audit)
        </label>
      </div>
      <div className="grid two">
        <div className="card">
          <h3>Phễu {jd ? `– ${jd.title}, ${jd.seniority}, ${jd.location}` : ""}</h3>
          {option && <EChart option={option} height={220} />}
          <p className="muted">
            Hàng lazy của JD:{" "}
            {Object.entries(funnel.data?.lazy ?? {})
              .map(([status, count]) => `${status} ${count}`)
              .join(" · ") || "trống"}{" "}
            (giới hạn {funnel.data?.lazy_cap ?? "–"} CV/JD)
          </p>
        </div>
        <div className="card">
          <h3>
            Shortlist ({list.data?.items.length ?? 0}) · đang chờ trích xuất lazy:{" "}
            <b>{list.data?.pending_extractions ?? 0}</b>
          </h3>
          <div className="scroll tall">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>CV</th>
                  {reveal && <th>Danh tính</th>}
                  <th>Điểm</th>
                  <th>must</th>
                  <th>nice</th>
                  <th>năm</th>
                  <th>cấp</th>
                  <th>nơi</th>
                  <th>Thiếu must</th>
                </tr>
              </thead>
              <tbody>
                {(list.data?.items ?? []).map((item, rank) => {
                  const who = names.get(item.cv_id);
                  const c = item.components;
                  return (
                    <tr key={item.cv_id}>
                      <td>{rank + 1}</td>
                      <td>{item.cv_id}</td>
                      {reveal && (
                        <td>
                          {who?.full_name ?? "–"}
                          {who?.birth_year ? (
                            <span className="muted" title="Chỉ hiển thị, không dùng để chấm">
                              {" "}
                              ({who.birth_year}*)
                            </span>
                          ) : null}
                        </td>
                      )}
                      <td>
                        <b>{fmtScore(item.score)}</b>
                      </td>
                      <td>{fmtScore(c.must_have)}</td>
                      <td>{fmtScore(c.nice_to_have)}</td>
                      <td>{fmtScore(c.years)}</td>
                      <td>{fmtScore(c.seniority)}</td>
                      <td>{fmtScore(c.location)}</td>
                      <td>{(c.missing_must ?? []).join(", ")}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {reveal && <p className="muted">* Năm sinh chỉ hiển thị, không dùng để chấm.</p>}
        </div>
      </div>
    </section>
  );
}

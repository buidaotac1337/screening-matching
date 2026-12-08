/** Màn 1 "Luồng": 3 process vẽ bằng bpmn-js, overlay bộ đếm, bấm nút để xem instance. */

import { type ReactNode, useCallback, useState } from "react";
import type { NodeInstance, ProcessInfo, ProcessStats } from "../api/types";
import { BpmnDiagram } from "../components/BpmnDiagram";
import { useEvents } from "../lib/events";
import { fmtSimTime } from "../lib/format";
import { useJson } from "../lib/useJson";
import { useText } from "../lib/useText";

/**
 * Màn Luồng.
 * @returns Phần tử.
 */
export function FlowScreen(): ReactNode {
  const { version, recent } = useEvents();
  const processes = useJson<ProcessInfo[]>("/processes");
  const [key, setKey] = useState("cv_ingestion");
  const [node, setNode] = useState<string | null>(null);
  const xml = useText(`/processes/${key}/xml`);
  const stats = useJson<ProcessStats>(`/processes/${key}/stats`, version);
  const instances = useJson<NodeInstance[]>(
    node ? `/processes/${key}/nodes/${node}/instances` : null,
    version,
  );
  const select = useCallback((id: string) => setNode(id), []);
  return (
    <section>
      <div className="tabs small">
        {(processes.data ?? []).map((p) => (
          <button
            type="button"
            key={p.key}
            className={p.key === key ? "active" : ""}
            onClick={() => {
              setKey(p.key);
              setNode(null);
            }}
          >
            {p.name}
          </button>
        ))}
      </div>
      <div className="muted">
        Instance:{" "}
        {Object.entries(stats.data?.instances ?? {})
          .map(([status, count]) => `${status} ${count}`)
          .join(" · ") || "chưa có"}
      </div>
      {xml && <BpmnDiagram xml={xml} counts={stats.data?.nodes ?? {}} onSelect={select} />}
      <div className="grid two">
        <div className="card">
          <h3>Instance tại nút {node ?? "(bấm một nút)"}</h3>
          <table>
            <thead>
              <tr>
                <th>Instance</th>
                <th>Khóa nghiệp vụ</th>
                <th>Biến tham chiếu</th>
                <th>Job</th>
              </tr>
            </thead>
            <tbody>
              {(instances.data ?? []).map((item) => (
                <tr key={item.id}>
                  <td>{item.id}</td>
                  <td>{item.business_key}</td>
                  <td>
                    <code>{JSON.stringify(item.variables)}</code>
                  </td>
                  <td>
                    {item.job
                      ? `${item.job.status}, còn ${item.job.retries} lần${item.job.error ? ` – ${item.job.error}` : ""}`
                      : "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h3>Sự kiện gần nhất (SSE)</h3>
          <ul className="events">
            {recent
              .filter((event) => event.process_key === key || event.process_key === null)
              .slice(0, 20)
              .map((event) => (
                <li key={event.id}>
                  <span className="muted">{fmtSimTime(event.ts)}</span> <b>{event.kind}</b>{" "}
                  {event.node_id ?? ""} {event.instance_id ?? ""}
                </li>
              ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

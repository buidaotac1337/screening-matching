/** Màn 2 "Theo dấu một CV": file gốc → text → IR (evidence tô trong text) → chuẩn hóa; N–1 bên dưới. */

import { type ReactNode, useMemo, useState } from "react";
import type { CvJobs, CvSummary, Trace } from "../api/types";
import { useEvents } from "../lib/events";
import { fmtScore } from "../lib/format";
import { segments } from "../lib/highlight";
import { useJson } from "../lib/useJson";

function asStrings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === "string")
    : [];
}

/** Kỹ năng của ground truth (gộp các công việc) để so với IR. */
function truthSkills(truth: Record<string, unknown> | null): Set<string> {
  const out = new Set(asStrings(truth?.skills));
  const jobs = Array.isArray(truth?.experiences) ? truth.experiences : [];
  for (const job of jobs) {
    if (job && typeof job === "object" && "skills" in job) {
      for (const skill of asStrings(job.skills)) {
        out.add(skill);
      }
    }
  }
  return out;
}

/**
 * Màn Theo dấu.
 * @returns Phần tử.
 */
export function TraceScreen(): ReactNode {
  const { version } = useEvents();
  const cvs = useJson<CvSummary[]>("/cvs?prefix=cv-t-&limit=500", version);
  const [picked, setPicked] = useState<string | null>(null);
  const [compare, setCompare] = useState(false);
  const cvId = picked ?? cvs.data?.find((cv) => cv.has_ir)?.doc_id ?? null;
  const trace = useJson<Trace>(cvId ? `/cvs/${cvId}/trace` : null, version);
  const jobs = useJson<CvJobs>(cvId ? `/cvs/${cvId}/jobs?k=10` : null, version);
  const t = trace.data;
  const raws = t?.ir?.ir.skills_raw ?? [];
  const parts = useMemo(
    () =>
      segments(
        t?.text?.text ?? "",
        raws.map((item) => item.raw),
      ),
    [t?.text?.text, raws],
  );
  const truth = compare ? truthSkills(t?.ground_truth ?? null) : null;
  return (
    <section>
      <div className="toolbar">
        <label>
          CV{" "}
          <select value={cvId ?? ""} onChange={(event) => setPicked(event.target.value)}>
            {(cvs.data ?? []).map((cv) => (
              <option key={cv.doc_id} value={cv.doc_id}>
                {cv.doc_id} {cv.has_ir ? "" : "(chưa trích xuất)"}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={compare}
            disabled={!t?.ground_truth}
            onChange={(event) => setCompare(event.target.checked)}
          />{" "}
          So với ground truth
        </label>
        {t?.extraction && (
          <span className="muted">
            run {t.extraction.run_id} · {t.extraction.valid ? "hợp lệ" : "không hợp lệ"} · token vào{" "}
            {t.extraction.tokens_in} (cache {t.extraction.tokens_cached}), ra{" "}
            {t.extraction.tokens_out}
          </span>
        )}
      </div>
      <div className="grid four">
        <div className="card">
          <h3>1. File gốc</h3>
          {cvId && t?.mime === "application/pdf" ? (
            <iframe title="CV gốc" src={`/cvs/${cvId}/file`} className="doc-frame" />
          ) : (
            cvId && <a href={`/cvs/${cvId}/file`}>Tải file DOCX</a>
          )}
        </div>
        <div className="card scroll">
          <h3>2. Text sau parse {t?.text ? `(${t.text.parser_version})` : ""}</h3>
          <pre className="text">
            {parts.map((part, index) =>
              part.mark ? (
                // biome-ignore lint/suspicious/noArrayIndexKey: đoạn text không có khóa riêng, thứ tự cố định
                <mark key={index}>{part.text}</mark>
              ) : (
                part.text
              ),
            )}
          </pre>
        </div>
        <div className="card scroll">
          <h3>3. IR trích xuất</h3>
          {t?.ir ? (
            <pre>{JSON.stringify({ ...t.ir.ir, skills_raw: undefined }, null, 1)}</pre>
          ) : (
            <p className="muted">Chưa có IR.</p>
          )}
        </div>
        <div className="card scroll">
          <h3>4. Chuẩn hóa</h3>
          <table>
            <thead>
              <tr>
                <th>raw</th>
                <th>canonical_id</th>
                <th>cách</th>
              </tr>
            </thead>
            <tbody>
              {raws.map((item) => {
                const wrong = truth !== null && (item.id === null || !truth.has(item.id));
                return (
                  <tr key={`${item.raw}-${item.id}`} className={wrong ? "wrong" : ""}>
                    <td>{item.raw}</td>
                    <td>{item.id ?? "∅ (chưa ánh xạ)"}</td>
                    <td>
                      {item.method} {item.score < 1 ? fmtScore(item.score) : ""}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {truth && (
            <p className="muted">
              Thiếu so với ground truth:{" "}
              {[...truth].filter((id) => !raws.some((item) => item.id === id)).join(", ") ||
                "không"}
            </p>
          )}
        </div>
      </div>
      <div className="card">
        <h3>N–1: điểm với các JD đang mở</h3>
        {jobs.error ? (
          <p className="muted">CV chưa có IR nên chưa chấm được.</p>
        ) : (
          <table>
            <tbody>
              {(jobs.data?.items ?? []).map((item) => (
                <tr key={item.jd_id}>
                  <td>{item.jd_id}</td>
                  <td>
                    <div className="bar" style={{ width: `${item.score * 100}%` }} />
                  </td>
                  <td>{fmtScore(item.score)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

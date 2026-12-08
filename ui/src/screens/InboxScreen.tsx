/** Màn 5 "Hộp việc recruiter": duyệt shortlist, duyệt phân bổ, xử lý thủ công; ghi đè bắt buộc lý do. */

import { type ReactNode, useState } from "react";
import { getJson, postJson } from "../api/client";
import type { Candidates, Identity, Pair, UserTask } from "../api/types";
import { useEvents } from "../lib/events";
import { fmtScore, fmtSimTime } from "../lib/format";
import { useJson } from "../lib/useJson";

const REVIEW_TOP = 10;

interface Item {
  id: string;
  cvId: string;
  label: string;
  score: number;
}

interface Choice {
  decision: "approve" | "override";
  reason: string;
}

function useItems(task: UserTask): Item[] {
  const jdId = typeof task.variables.jdId === "string" ? task.variables.jdId : null;
  const batchId = typeof task.variables.batchId === "string" ? task.variables.batchId : null;
  const shortlist = useJson<Candidates>(
    task.node_id === "reviewShortlist" && jdId ? `/jds/${jdId}/candidates?k=${REVIEW_TOP}` : null,
  );
  const batch = useJson<{ pairs: Pair[] }>(
    task.node_id === "reviewAssignment" && batchId ? `/assignment-batches/${batchId}` : null,
  );
  if (shortlist.data) {
    return shortlist.data.items.map((c) => ({
      id: `${jdId}:${c.cv_id}`,
      cvId: c.cv_id,
      label: c.cv_id,
      score: c.score,
    }));
  }
  return (batch.data?.pairs ?? []).slice(0, 50).map((p) => ({
    id: `${batchId}:${p.cv_id}:${p.jd_id}`,
    cvId: p.cv_id,
    label: `${p.cv_id} → ${p.jd_id}`,
    score: p.score,
  }));
}

/** Nút mở danh tính một CV; mỗi lần mở ghi `audit_log` (SPEC §4K). */
function RevealName(props: { cvId: string }): ReactNode {
  const [who, setWho] = useState<Identity | null>(null);
  if (who) {
    return (
      <span>
        {who.full_name ?? "–"}
        {who.birth_year ? (
          <span className="muted" title="Chỉ hiển thị, không dùng để chấm">
            {" "}
            ({who.birth_year}*)
          </span>
        ) : null}
      </span>
    );
  }
  return (
    <button
      type="button"
      title="Ghi audit_log"
      onClick={() =>
        getJson<{ identity: Identity }>(`/cvs/${props.cvId}/identity`).then((r) =>
          setWho(r.identity),
        )
      }
    >
      Danh tính
    </button>
  );
}

function TaskCard(props: { task: UserTask; onDone: () => void }): ReactNode {
  const { task } = props;
  const items = useItems(task);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [resolution, setResolution] = useState("");
  const [error, setError] = useState<string | null>(null);
  const manual = task.node_id === "manualReview";
  const choice = (id: string): Choice => choices[id] ?? { decision: "approve", reason: "" };
  const missingReason = Object.values(choices).some(
    (c) => c.decision === "override" && !c.reason.trim(),
  );
  const submit = (): void => {
    const decisions = items.map((item) => ({ item_id: item.id, ...choice(item.id) }));
    postJson(`/tasks/${task.id}/complete`, manual ? { resolution } : { decisions })
      .then(props.onDone)
      .catch((reason: unknown) => setError(String(reason)));
  };
  return (
    <div className="card">
      <h3>
        {task.name}{" "}
        <span className="muted">
          · {task.process_key} · {fmtSimTime(task.created_at)}
        </span>
      </h3>
      <code>{JSON.stringify(task.variables)}</code>
      {manual ? (
        <label className="block">
          Kết quả xử lý thủ công:{" "}
          <input value={resolution} onChange={(event) => setResolution(event.target.value)} />
        </label>
      ) : (
        <table>
          <tbody>
            {items.map((item) => {
              const c = choice(item.id);
              return (
                <tr key={item.id}>
                  <td>{item.label}</td>
                  <td>
                    <RevealName cvId={item.cvId} />
                  </td>
                  <td>{fmtScore(item.score)}</td>
                  <td>
                    <select
                      value={c.decision}
                      onChange={(event) =>
                        setChoices({
                          ...choices,
                          [item.id]: { ...c, decision: event.target.value as Choice["decision"] },
                        })
                      }
                    >
                      <option value="approve">duyệt</option>
                      <option value="override">ghi đè</option>
                    </select>
                  </td>
                  <td>
                    {c.decision === "override" && (
                      <input
                        placeholder="Lý do (bắt buộc)"
                        value={c.reason}
                        onChange={(event) =>
                          setChoices({
                            ...choices,
                            [item.id]: { ...c, reason: event.target.value },
                          })
                        }
                      />
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <button
        type="button"
        disabled={missingReason || (manual && !resolution.trim())}
        onClick={submit}
      >
        Hoàn thành task
      </button>
      <span className="muted">
        {" "}
        Không có auto-reject: ứng viên không được chọn vẫn ở trạng thái "chưa xử lý".
      </span>
      {error && <p className="warn">{error}</p>}
    </div>
  );
}

/**
 * Màn Hộp việc.
 * @returns Phần tử.
 */
export function InboxScreen(): ReactNode {
  const { version } = useEvents();
  const open = useJson<UserTask[]>("/tasks?status=open", version);
  const done = useJson<UserTask[]>("/tasks?status=completed", version);
  return (
    <section>
      <h3>Task đang mở ({open.data?.length ?? 0})</h3>
      {(open.data ?? []).map((task) => (
        <TaskCard key={task.id} task={task} onDone={open.reload} />
      ))}
      <div className="card">
        <h3>Đã hoàn thành</h3>
        <ul>
          {(done.data ?? []).slice(0, 20).map((task) => (
            <li key={task.id}>
              {task.name} · {task.process_key} · <code>{JSON.stringify(task.outcome)}</code>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

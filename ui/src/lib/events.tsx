/** Một kết nối SSE `GET /events` dùng chung cho cả ứng dụng (không polling dày, SPEC §4L). */

import { createContext, type ReactNode, useContext, useEffect, useState } from "react";

/** Loại sự kiện engine và demo phát ra. */
export const EVENT_KINDS = [
  "instance_started",
  "node_entered",
  "instance_completed",
  "job_created",
  "job_locked",
  "job_completed",
  "job_failed",
  "job_dead",
  "job_requeued",
  "bpmn_error",
  "task_created",
  "task_completed",
  "demo_rescored",
] as const;

/** Một sự kiện đã nhận. */
export interface EngineEvent {
  id: number;
  ts: string;
  kind: string;
  process_key: string | null;
  instance_id: string | null;
  node_id: string | null;
  [key: string]: unknown;
}

interface EventsState {
  version: number;
  recent: EngineEvent[];
  connected: boolean;
}

const RECENT = 50;
const FLUSH_MS = 400;
const EventsContext = createContext<EventsState>({ version: 0, recent: [], connected: false });

/**
 * Mở SSE và gom sự kiện theo lô (mỗi 400 ms) để màn hình không render lại theo từng sự kiện.
 * @param props Con.
 * @returns Provider.
 */
export function EventsProvider(props: { children: ReactNode }): ReactNode {
  const [state, setState] = useState<EventsState>({ version: 0, recent: [], connected: false });
  useEffect(() => {
    const source = new EventSource("/events");
    let buffer: EngineEvent[] = [];
    const onEvent = (message: MessageEvent<string>): void => {
      buffer.push(JSON.parse(message.data) as EngineEvent);
    };
    for (const kind of EVENT_KINDS) {
      source.addEventListener(kind, onEvent);
    }
    source.onopen = () => setState((s) => ({ ...s, connected: true }));
    source.onerror = () => setState((s) => ({ ...s, connected: false }));
    const timer = window.setInterval(() => {
      if (buffer.length === 0) {
        return;
      }
      const batch = buffer;
      buffer = [];
      setState((s) => ({
        version: s.version + 1,
        recent: [...batch.reverse(), ...s.recent].slice(0, RECENT),
        connected: true,
      }));
    }, FLUSH_MS);
    return () => {
      window.clearInterval(timer);
      source.close();
    };
  }, []);
  return <EventsContext.Provider value={state}>{props.children}</EventsContext.Provider>;
}

/**
 * Trạng thái SSE: `version` tăng mỗi khi có lô sự kiện mới, dùng làm khóa tải lại dữ liệu.
 * @returns Trạng thái.
 */
export function useEvents(): EventsState {
  return useContext(EventsContext);
}

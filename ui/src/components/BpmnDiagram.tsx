/** Sơ đồ BPMN bằng bpmn-js (viewer, giữ logo bpmn.io theo giấy phép) kèm overlay bộ đếm. */

import "bpmn-js/dist/assets/diagram-js.css";
import "bpmn-js/dist/assets/bpmn-js.css";
import NavigatedViewer from "bpmn-js/lib/NavigatedViewer";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { drawableCounts } from "../lib/overlays";
import { bpmnColors } from "../theme/palette";

interface Overlays {
  add(
    id: string,
    type: string,
    overlay: { position: { top: number; right: number }; html: HTMLElement },
  ): string;
  remove(filter: { type: string }): void;
}

interface Canvas {
  zoom(level: "fit-viewport"): void;
  addMarker(id: string, marker: string): void;
  removeMarker(id: string, marker: string): void;
}

interface ElementRegistry {
  get(id: string): unknown;
}

interface EventBus {
  on(event: string, callback: (event: { element: { id: string; type: string } }) => void): void;
}

/** Bộ đếm của một nút: job theo trạng thái và task mở. */
export type NodeCounts = Record<string, number>;

const BADGES: readonly [string, string][] = [
  ["locked", "đang chạy"],
  ["pending", "chờ"],
  ["error", "lỗi"],
  ["dead", "dead-letter"],
  ["open_tasks", "task mở"],
];

function badge(counts: NodeCounts): HTMLElement {
  const box = document.createElement("div");
  box.className = "bpmn-badges";
  for (const [key, label] of BADGES) {
    const value = counts[key] ?? 0;
    if (value > 0) {
      const item = document.createElement("span");
      item.className = `badge badge-${key}`;
      item.title = label;
      item.textContent = String(value);
      box.append(item);
    }
  }
  return box;
}

/**
 * Sơ đồ một process.
 * @param props XML, bộ đếm theo nút và callback khi bấm nút.
 * @returns Phần tử.
 */
export function BpmnDiagram(props: {
  xml: string;
  counts: Record<string, NodeCounts>;
  onSelect: (nodeId: string) => void;
}): ReactNode {
  const host = useRef<HTMLDivElement>(null);
  const viewer = useRef<NavigatedViewer | null>(null);
  // Viewer mới được gán ngay, nhưng chỉ vẽ overlay được sau khi importXML xong.
  const imported = useRef(false);
  const [ready, setReady] = useState(0);
  const { xml, onSelect } = props;

  useEffect(() => {
    if (!host.current) {
      return;
    }
    const instance = new NavigatedViewer({ container: host.current, bpmnRenderer: bpmnColors() });
    viewer.current = instance;
    imported.current = false;
    let alive = true;
    instance
      .importXML(xml)
      .then(() => {
        if (!alive) {
          return;
        }
        imported.current = true;
        instance.get<Canvas>("canvas").zoom("fit-viewport");
        instance.get<EventBus>("eventBus").on("element.click", (event) => {
          if (event.element.type !== "bpmn:Process") {
            onSelect(event.element.id);
          }
        });
        setReady((n) => n + 1);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      instance.destroy();
      viewer.current = null;
    };
  }, [xml, onSelect]);

  useEffect(() => {
    const instance = viewer.current;
    if (!instance || ready === 0 || !imported.current) {
      return;
    }
    const overlays = instance.get<Overlays>("overlays");
    const canvas = instance.get<Canvas>("canvas");
    const registry = instance.get<ElementRegistry>("elementRegistry");
    overlays.remove({ type: "counts" });
    for (const [nodeId, counts] of drawableCounts(props.counts, (id) =>
      Boolean(registry.get(id)),
    )) {
      overlays.add(nodeId, "counts", { position: { top: -14, right: 14 }, html: badge(counts) });
      const active = (counts.locked ?? 0) + (counts.pending ?? 0) + (counts.open_tasks ?? 0) > 0;
      canvas.removeMarker(nodeId, "node-active");
      if (active) {
        canvas.addMarker(nodeId, "node-active");
      }
    }
  }, [props.counts, ready]);

  return <div ref={host} className="bpmn-host" />;
}

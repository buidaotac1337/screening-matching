/** Khung ứng dụng: thanh demo và 6 màn hình (SPEC §4L). */

import { type ReactNode, useEffect, useState } from "react";
import { DemoBar } from "./components/DemoBar";
import { EventsProvider } from "./lib/events";
import { AssignmentScreen } from "./screens/AssignmentScreen";
import { FlowScreen } from "./screens/FlowScreen";
import { InboxScreen } from "./screens/InboxScreen";
import { OpsScreen } from "./screens/OpsScreen";
import { ShortlistScreen } from "./screens/ShortlistScreen";
import { TraceScreen } from "./screens/TraceScreen";

const SCREENS: readonly { id: string; title: string; render: () => ReactNode }[] = [
  { id: "flow", title: "1. Luồng", render: () => <FlowScreen /> },
  { id: "trace", title: "2. Theo dấu một CV", render: () => <TraceScreen /> },
  { id: "shortlist", title: "3. JD → ứng viên", render: () => <ShortlistScreen /> },
  { id: "assign", title: "4. Phân bổ M–N", render: () => <AssignmentScreen /> },
  { id: "inbox", title: "5. Hộp việc recruiter", render: () => <InboxScreen /> },
  { id: "ops", title: "6. Vận hành", render: () => <OpsScreen /> },
];

function currentHash(): string {
  return window.location.hash.replace("#", "") || "flow";
}

/**
 * Ứng dụng.
 * @returns Phần tử gốc.
 */
export function App(): ReactNode {
  const [screen, setScreen] = useState(currentHash);
  useEffect(() => {
    const onHash = (): void => setScreen(currentHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const active = SCREENS.find((item) => item.id === screen) ?? SCREENS[0];
  return (
    <EventsProvider>
      <header>
        <h1>Sàng lọc và ghép CV–JD</h1>
        <span className="muted">dữ liệu tổng hợp</span>
        <DemoBar />
      </header>
      <nav className="tabs">
        {SCREENS.map((item) => (
          <a key={item.id} href={`#${item.id}`} className={item.id === active?.id ? "active" : ""}>
            {item.title}
          </a>
        ))}
      </nav>
      <main>{active?.render()}</main>
    </EventsProvider>
  );
}

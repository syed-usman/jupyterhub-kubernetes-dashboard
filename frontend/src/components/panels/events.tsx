import { useState } from "react";
import { ago } from "../../format";
import type { Snapshot } from "../../types";
import { Panel, StatusDot } from "../charts";

export function Events({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  const [warningsOnly, setWarningsOnly] = useState(false);
  const list = s.events.filter((e) => !warningsOnly || e.type === "Warning").slice(0, 60);
  const warnings = s.events.filter((e) => e.type === "Warning").length;
  return (
    <Panel
      id="events"
      title="Events"
      subtitle={`${s.events.length} in the namespace recently · ${warnings} warnings`}
      className="span-12"
      actions={
        <button className={`text-btn${warningsOnly ? " on" : ""}`} onClick={() => setWarningsOnly(!warningsOnly)}>
          {warningsOnly ? "Show all" : "Warnings only"}
        </button>
      }
    >
      <ul className="events">
        {list.map((e, i) => (
          <li key={i} className={e.type === "Warning" ? "warn" : ""}>
            <span className="ev-time mono">{ago(e.time, now)}</span>
            <StatusDot status={e.type === "Warning" ? "warning" : "info"} />
            <span className="ev-reason">{e.reason}</span>
            <span className="ev-object mono">{e.object}</span>
            <span className="ev-msg">
              {e.message}
              {e.count > 1 && <span className="muted"> ×{e.count}</span>}
            </span>
          </li>
        ))}
        {list.length === 0 && <li className="empty">No events.</li>}
      </ul>
    </Panel>
  );
}

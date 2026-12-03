import { useMemo } from "react";
import { issues, type Issue } from "../../insights";
import type { Snapshot } from "../../types";
import { Panel, StatusDot } from "../charts";

export function Attention({ s }: { s: Snapshot }) {
  const list = useMemo(() => issues(s), [s]);
  return (
    <Panel
      id="attention"
      title="Needs attention"
      subtitle={list.length ? `${list.length} item${list.length > 1 ? "s" : ""}, most severe first` : undefined}
      className="span-12"
    >
      {list.length === 0 ? (
        <div className="all-clear">
          <StatusDot status="ok" label="All clear. Every component is ready and nothing is waiting." />
        </div>
      ) : (
        <ul className="issues">
          {list.map((i, idx) => (
            <IssueRow key={idx} i={i} />
          ))}
        </ul>
      )}
    </Panel>
  );
}

function IssueRow({ i }: { i: Issue }) {
  const body = (
    <>
      <StatusDot status={i.severity} />
      <div>
        <div className="issue-title">{i.title}</div>
        {i.detail && <div className="issue-detail">{i.detail}</div>}
      </div>
    </>
  );
  return <li className={`issue sev-${i.severity}`}>{i.anchor ? <a href={`#${i.anchor}`}>{body}</a> : body}</li>;
}

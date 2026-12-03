import { cores, duration, gib, secondsSince } from "../../format";
import type { NodeInfo, Snapshot } from "../../types";
import { Meter, Panel, StatusDot } from "../charts";

export function Nodes({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  return (
    <Panel
      id="nodes"
      title="Nodes"
      subtitle={
        <>
          Bars show requested resources out of allocatable; the tick marks actual usage. Pools come from{" "}
          <code>hub.jupyter.org/node-purpose</code>.
        </>
      }
      className="span-12"
    >
      <div className="nodes">
        {s.nodes.map((n) => (
          <NodeCard key={n.name} n={n} now={now} />
        ))}
      </div>
    </Panel>
  );
}

function NodeCard({ n, now }: { n: NodeInfo; now: number }) {
  const status = !n.ready ? "critical" : !n.schedulable ? "warning" : "ok";
  return (
    <div className={`node purpose-${n.purpose}`}>
      <div className="node-head">
        <StatusDot status={status} label={!n.ready ? "NotReady" : !n.schedulable ? "Cordoned" : undefined} />
        <span className={`purpose-tag ${n.purpose}`}>{n.purpose === "any" ? "unlabelled" : n.purpose}</span>
        <span className="node-age">{duration(secondsSince(n.created, now))}</span>
      </div>
      <div className="node-name mono" title={n.name}>
        {n.name}
      </div>
      <div className="node-meta">{[n.instance_type, n.zone, n.pool].filter(Boolean).join(" · ")}</div>
      <div className="node-meter">
        <span>CPU</span>
        <Meter value={n.requested.cpu ?? 0} max={n.allocatable.cpu ?? 0} usage={n.usage?.cpu} label="CPU requested of allocatable" />
        <span className="mono">
          {cores(n.requested.cpu)}/{cores(n.allocatable.cpu)}
        </span>
      </div>
      <div className="node-meter">
        <span>Mem</span>
        <Meter value={n.requested.memory ?? 0} max={n.allocatable.memory ?? 0} usage={n.usage?.memory} label="Memory requested of allocatable" />
        <span className="mono">
          {gib(n.requested.memory)}/{gib(n.allocatable.memory)}G
        </span>
      </div>
      {(n.allocatable.gpu ?? 0) > 0 && (
        <div className="node-meter">
          <span>GPU</span>
          <Meter value={n.requested.gpu ?? 0} max={n.allocatable.gpu ?? 0} label="GPUs requested of allocatable" />
          <span className="mono">
            {n.requested.gpu ?? 0}/{n.allocatable.gpu}
          </span>
        </div>
      )}
      <div className="node-pods">
        <span>
          <b>{n.user_pods}</b> user servers
        </span>
        {n.placeholder_pods > 0 && (
          <span>
            <b>{n.placeholder_pods}</b> placeholders
          </span>
        )}
        <span>
          <b>{n.pods_total}</b>/{n.pods_allocatable} pods
        </span>
      </div>
    </div>
  );
}

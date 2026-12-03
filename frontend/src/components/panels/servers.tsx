import { useMemo, useState } from "react";
import { NEAR_CULL_FRACTION } from "../../constants";
import { ago, bytes, cores, duration, secondsSince, shortImage } from "../../format";
import { cullFraction } from "../../insights";
import type { ServerInfo, Snapshot } from "../../types";
import { Panel, StatusDot } from "../charts";

type SortKey = "user" | "state" | "idle" | "cpu" | "mem" | "gpu" | "age" | "node";

function memLimitOf(x: ServerInfo): number | null {
  return x.pod?.limits.memory ?? x.pod?.requests.memory ?? null;
}

export function Servers({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  const [q, setQ] = useState("");
  const [state, setState] = useState<"all" | "running" | "spawning" | "problems">("all");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "idle", dir: -1 });
  const cull = s.deployment.cull_timeout;
  const hasGpu = s.servers.some((x) => (x.pod?.requests.gpu ?? 0) > 0);

  const rows = useMemo(() => {
    const idle = (x: ServerInfo) => secondsSince(x.last_activity, now) ?? -1;
    const val: Record<SortKey, (x: ServerInfo) => number | string> = {
      user: (x) => x.user,
      state: (x) => x.state,
      idle,
      cpu: (x) => x.pod?.usage?.cpu ?? -1,
      mem: (x) => (x.pod?.usage?.memory ?? -1) / (memLimitOf(x) || 1),
      gpu: (x) => x.pod?.requests.gpu ?? 0,
      age: (x) => secondsSince(x.started, now) ?? -1,
      node: (x) => x.pod?.node ?? "",
    };
    return s.servers
      .filter((x) => !q || `${x.user} ${x.profile ?? ""} ${x.pod?.node ?? ""} ${x.groups.join(" ")}`.toLowerCase().includes(q.toLowerCase()))
      .filter((x) =>
        state === "all" ? true : state === "problems" ? !!x.pod?.reason || x.state !== "running" : x.state === state,
      )
      .sort((a, b) => {
        const va = val[sort.key](a);
        const vb = val[sort.key](b);
        return (va < vb ? -1 : va > vb ? 1 : 0) * sort.dir;
      });
  }, [s, q, state, sort, now]);

  const th = (key: SortKey, label: string, num = false) => (
    <th className={num ? "num" : ""} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button className="sort" onClick={() => setSort((p) => ({ key, dir: p.key === key ? (-p.dir as 1 | -1) : key === "user" || key === "node" ? 1 : -1 }))}>
        {label}
        {sort.key === key ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
      </button>
    </th>
  );

  return (
    <Panel
      id="servers"
      title="User servers"
      subtitle={`${s.servers.length} servers · ${
        cull > 0 ? `idle bar fills toward the ${duration(cull)} cull timeout` : "culling is off"
      }`}
      className="span-12"
      actions={
        <div className="filters">
          <input type="search" placeholder="Filter user, profile, node…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter servers" />
          <div className="seg" role="group" aria-label="State">
            {(["all", "running", "spawning", "problems"] as const).map((k) => (
              <button key={k} className={state === k ? "on" : ""} aria-pressed={state === k} onClick={() => setState(k)}>
                {k}
              </button>
            ))}
          </div>
        </div>
      }
    >
      <div className="table-wrap">
        <table className="servers">
          <thead>
            <tr>
              {th("user", "User")}
              {th("state", "State")}
              {th("idle", "Idle")}
              {th("cpu", "CPU", true)}
              {th("mem", "Memory", true)}
              {hasGpu && th("gpu", "GPU", true)}
              <th>Profile</th>
              {th("node", "Node")}
              {th("age", "Started", true)}
            </tr>
          </thead>
          <tbody>
            {rows.map((x) => {
              const idle = secondsSince(x.last_activity, now);
              const f = Math.min(1, cullFraction(idle, cull) ?? 0);
              const sev = f >= NEAR_CULL_FRACTION ? "critical" : f >= 0.5 ? "warning" : "normal";
              const memLimit = memLimitOf(x);
              return (
                <tr key={`${x.user}/${x.server_name}`}>
                  <td>
                    <span className="user">{x.user}</span>
                    {x.server_name && <span className="muted"> / {x.server_name}</span>}
                    {x.admin && <span className="tag">admin</span>}
                    {x.groups[0] && <span className="muted small"> {x.groups.join(", ")}</span>}
                  </td>
                  <td>
                    {x.state === "orphaned" ? (
                      <StatusDot status="warning" label="not known to the hub" />
                    ) : x.pod?.reason ? (
                      <StatusDot status="warning" label={x.pod.reason} />
                    ) : x.state === "running" ? (
                      <StatusDot status="ok" label="running" />
                    ) : (
                      <StatusDot status="info" label={x.state} />
                    )}
                  </td>
                  <td className="idle-cell">
                    <div className="idle-bar" title={cull > 0 ? `Culled after ${duration(cull)} idle` : "Culling is off"}>
                      <div className={`idle-fill ${sev}`} style={{ width: `${f * 100}%` }} />
                    </div>
                    <span className="mono">{idle == null ? "–" : duration(idle)}</span>
                  </td>
                  <td className="num mono">
                    {cores(x.pod?.usage?.cpu)}
                    <span className="muted"> / {cores(x.pod?.limits.cpu ?? x.pod?.requests.cpu)}</span>
                  </td>
                  <td className="num mono">
                    {bytes(x.pod?.usage?.memory, 1)}
                    <span className="muted"> / {bytes(memLimit, 0)}</span>
                  </td>
                  {hasGpu && (
                    <td className="num mono">{x.pod?.requests.gpu ? x.pod.requests.gpu : <span className="muted">–</span>}</td>
                  )}
                  <td>{x.profile ?? <span className="muted">{shortImage(x.pod?.image).split(":")[0].split("/").pop()}</span>}</td>
                  <td className="mono small">{x.pod?.node ?? "–"}</td>
                  <td className="num">{ago(x.started, now)}</td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={hasGpu ? 9 : 8} className="empty">
                  No servers match.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

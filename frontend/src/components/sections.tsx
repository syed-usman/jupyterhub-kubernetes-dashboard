import { useMemo, useState } from "react";
import { STATIC_DEMO } from "../api";
import { ago, bytes, clock, cores, duration, gib, pct, secondsSince, shortImage } from "../format";
import { issues, userNodes, type Issue } from "../insights";
import type { HistoryPoint, Me, NodeInfo, ServerInfo, Snapshot } from "../types";
import { Histogram, Legend, LineChart, Meter, Panel, Sparkline, StatusDot } from "./charts";

const SOURCE_LABELS: [string, string][] = [
  ["kubernetes", "Kubernetes"],
  ["hub_api", "Hub API"],
  ["hub_metrics", "Hub metrics"],
  ["metrics_server", "metrics-server"],
];

// --- header -------------------------------------------------------------------

export function Header({
  s,
  me,
  theme,
  onTheme,
  stale,
}: {
  s: Snapshot;
  me: Me | null;
  theme: string;
  onTheme: () => void;
  stale: boolean;
}) {
  const d = s.deployment;
  return (
    <header className="top">
      <div className="brand">
        <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden>
          <circle cx="16" cy="16" r="12" fill="none" stroke="var(--accent)" strokeWidth="2.5" />
          <circle cx="16" cy="16" r="4" fill="var(--s2)" />
          <path d="M16 1v5M16 26v5M1 16h5M26 16h5" stroke="var(--accent)" strokeWidth="2" />
        </svg>
        <div>
          <h1>
            JupyterHub <span>Kubernetes Dashboard</span>
          </h1>
          <div className="chips">
            {d.release && <Chip k="release" v={d.release} />}
            <Chip k="namespace" v={d.namespace} />
            {d.chart_version && <Chip k="z2jh" v={d.chart_version} />}
            {d.hub_version && <Chip k="jupyterhub" v={d.hub_version} />}
            {d.kubernetes_version && <Chip k="k8s" v={d.kubernetes_version.replace(/^v/, "").split("-")[0]} />}
            <Chip k="cull" v={duration(d.cull_timeout)} />
          </div>
        </div>
      </div>
      <div className="top-right">
        <div className="sources" aria-label="Data sources">
          {SOURCE_LABELS.map(([k, label]) =>
            s.sources[k] ? (
              <span key={k} className={`source ${s.sources[k].ok ? "ok" : "bad"}`} title={s.sources[k].error ?? "OK"}>
                <span className="led" />
                {label}
              </span>
            ) : null,
          )}
        </div>
        <div className="meta">
          {s.demo && <span className="demo-badge">{STATIC_DEMO ? "Live demo · simulated cluster" : "Demo data"}</span>}
          <span className={stale ? "stale" : ""}>
            {STATIC_DEMO ? "Snapshot" : "Updated"} {clock(s.generated_at)}
          </span>
          {me?.name && <span className="who">{me.name}</span>}
          <button className="icon-btn" onClick={onTheme} aria-label="Toggle light and dark theme">
            {theme === "dark" ? "☀" : "☾"}
          </button>
        </div>
      </div>
    </header>
  );
}

function Chip({ k, v }: { k: string; v: string }) {
  return (
    <span className="chip">
      <span>{k}</span>
      {v}
    </span>
  );
}

// --- KPIs ---------------------------------------------------------------------

export function Kpis({ s, history }: { s: Snapshot; history: HistoryPoint[] }) {
  const running = s.servers.filter((x) => x.state === "running").length;
  const spawning = s.servers.filter((x) => x.state === "spawning").length;
  const now = Date.parse(s.generated_at);
  const active = s.servers.filter((x) => x.state === "running" && (secondsSince(x.last_activity, now) ?? 1e9) < 300).length;
  const un = userNodes(s.nodes);
  const memReq = un.reduce((a, n) => a + (n.requested.memory ?? 0), 0);
  const memAlloc = un.reduce((a, n) => a + (n.allocatable.memory ?? 0), 0);
  const ph = s.components.find((c) => c.component === "user-placeholder");
  const sp = s.hub_metrics?.spawn;
  const spark = (f: (p: HistoryPoint) => number) => history.slice(-60).map(f);

  return (
    <div className="kpis">
      <Kpi label="Running servers" value={running} sub={s.total_users != null ? `of ${s.total_users} users` : undefined} spark={spark((p) => p.running)} />
      <Kpi label="Active in last 5 min" value={active} sub={running ? `${pct(active / running)} of running` : undefined} spark={spark((p) => p.active)} />
      <Kpi label="Spawning now" value={spawning} sub={sp ? `${sp.success.toLocaleString()} spawns since hub start` : undefined} />
      <Kpi label="Spawn time p50 / p95" value={sp?.p50 != null ? `${duration(sp.p50)} / ${duration(sp.p95)}` : "–"} sub={sp ? `${pct(sp.failure / Math.max(1, sp.success + sp.failure))} failed` : "hub metrics unavailable"} />
      <Kpi label="User-node memory requested" value={memAlloc ? pct(memReq / memAlloc) : "–"} sub={`${gib(memReq)} of ${gib(memAlloc)} GiB on ${un.length} nodes`} spark={spark((p) => (p.mem_allocatable ? p.mem_requested / p.mem_allocatable : 0))} />
      <Kpi label="Headroom (placeholders)" value={ph ? `${ph.ready} / ${ph.desired}` : "off"} sub={ph ? (ph.ready < ph.desired ? "waiting for scale-up" : "room for new users") : "scheduling.userPlaceholder"} />
    </div>
  );
}

function Kpi({ label, value, sub, spark }: { label: string; value: string | number; sub?: string; spark?: number[] }) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className="kpi-row">
        <div className="kpi-value">{value}</div>
        {spark && <Sparkline values={spark} />}
      </div>
      {sub && <div className="kpi-sub">{sub}</div>}
    </div>
  );
}

// --- attention ------------------------------------------------------------------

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

// --- activity + capacity charts -----------------------------------------------

function TableToggle({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return (
    <button className="text-btn" onClick={() => set(!on)} aria-pressed={on}>
      {on ? "Chart" : "Table"}
    </button>
  );
}

function HistoryTable({ history, cols }: { history: HistoryPoint[]; cols: [string, (p: HistoryPoint) => string][] }) {
  const rows = history.filter((_, i) => i % Math.max(1, Math.floor(history.length / 24)) === 0 || i === history.length - 1);
  return (
    <div className="table-wrap short">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            {cols.map(([c]) => (
              <th key={c} className="num">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.reverse().map((p) => (
            <tr key={p.t}>
              <td>{clock(p.t)}</td>
              {cols.map(([c, f]) => (
                <td key={c} className="num">
                  {f(p)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ActivityChart({ history }: { history: HistoryPoint[] }) {
  const [table, setTable] = useState(false);
  const times = history.map((p) => Date.parse(p.t));
  return (
    <Panel
      title="User servers over time"
      subtitle="Running servers, and how many of them were used in the last 5 minutes"
      className="span-6"
      actions={<TableToggle on={table} set={setTable} />}
    >
      {table ? (
        <HistoryTable history={history} cols={[["Running", (p) => `${p.running}`], ["Active", (p) => `${p.active}`], ["Spawning", (p) => `${p.spawning}`]]} />
      ) : (
        <>
          <Legend items={[{ label: "Running", color: "var(--s1)" }, { label: "Active", color: "var(--s2)" }]} />
          <LineChart
            times={times}
            height={220}
            format={(v) => `${Math.round(v)}`}
            series={[
              { key: "running", label: "running", color: "var(--s1)", values: history.map((p) => p.running) },
              { key: "active", label: "active", color: "var(--s2)", values: history.map((p) => p.active) },
            ]}
          />
        </>
      )}
    </Panel>
  );
}

export function CapacityCharts({ history }: { history: HistoryPoint[] }) {
  const [table, setTable] = useState(false);
  const times = history.map((p) => Date.parse(p.t));
  const GiB = 1024 ** 3;
  return (
    <Panel
      title="User-node capacity"
      subtitle="What servers reserve (requests) and actually use, against what the user nodes can hold"
      className="span-6"
      actions={<TableToggle on={table} set={setTable} />}
    >
      {table ? (
        <HistoryTable
          history={history}
          cols={[
            ["CPU req", (p) => cores(p.cpu_requested)],
            ["CPU used", (p) => cores(p.cpu_used)],
            ["CPU alloc", (p) => cores(p.cpu_allocatable)],
            ["Mem req", (p) => bytes(p.mem_requested)],
            ["Mem used", (p) => bytes(p.mem_used)],
            ["Mem alloc", (p) => bytes(p.mem_allocatable)],
          ]}
        />
      ) : (
        <>
          <Legend items={[{ label: "Requested", color: "var(--s1)" }, { label: "Used", color: "var(--s2)" }, { label: "Allocatable", reference: true }]} />
          <div className="multiples">
            <div>
              <div className="multiple-title">CPU (cores)</div>
              <LineChart
                times={times}
                height={190}
                format={(v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1))}
                reference={{ label: "alloc", values: history.map((p) => p.cpu_allocatable) }}
                series={[
                  { key: "req", label: "req", color: "var(--s1)", values: history.map((p) => p.cpu_requested) },
                  { key: "used", label: "used", color: "var(--s2)", values: history.map((p) => p.cpu_used) },
                ]}
              />
            </div>
            <div>
              <div className="multiple-title">Memory (GiB)</div>
              <LineChart
                times={times}
                height={190}
                format={(v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1))}
                reference={{ label: "alloc", values: history.map((p) => p.mem_allocatable / GiB) }}
                series={[
                  { key: "req", label: "req", color: "var(--s1)", values: history.map((p) => p.mem_requested / GiB) },
                  { key: "used", label: "used", color: "var(--s2)", values: history.map((p) => (p.mem_used == null ? null : p.mem_used / GiB)) },
                ]}
              />
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

// --- components -----------------------------------------------------------------

const COMPONENT_HELP: Record<string, string> = {
  hub: "JupyterHub itself: login, spawning, the REST API",
  proxy: "configurable-http-proxy, routes traffic to the hub and user servers",
  autohttps: "Traefik, terminates TLS with Let's Encrypt",
  "user-scheduler": "Packs user pods tightly so idle nodes can scale down",
  "continuous-image-puller": "Pre-pulls user images on every user node",
  "hook-image-puller": "Pulls new images before a helm upgrade completes",
  "user-placeholder": "Low-priority pods that hold room for new users",
};

export function Components({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  return (
    <Panel id="components" title="Z2JH components" subtitle="The workloads the jupyterhub chart deploys" className="span-7">
      <div className="components">
        {s.components.map((c) => {
          const oldest = c.pods.reduce<string | null>((a, p) => (!a || (p.created && p.created < a) ? p.created : a), null);
          return (
            <div key={c.component} className={`component status-border-${c.status}`}>
              <div className="component-head">
                <StatusDot status={c.status} />
                <div className="component-name">{c.component}</div>
                <div className="component-ready">
                  {c.ready}/{c.desired}
                </div>
              </div>
              <div className="component-help">{COMPONENT_HELP[c.component] ?? c.kind}</div>
              <div className="component-meta">
                <span>{c.kind}</span>
                {oldest && <span>up {duration(secondsSince(oldest, now))}</span>}
                {c.restarts > 0 && <span className="warn-text">{c.restarts} restarts</span>}
              </div>
              {c.images[0] && <div className="component-image mono">{shortImage(c.images[0])}</div>}
              {c.pods.some((p) => p.reason) && (
                <div className="component-reasons">
                  {c.pods
                    .filter((p) => p.reason)
                    .slice(0, 3)
                    .map((p) => (
                      <div key={p.name} className="mono">
                        {p.name}: {p.reason}
                      </div>
                    ))}
                </div>
              )}
            </div>
          );
        })}
        {s.components.length === 0 && <div className="empty">No Z2JH workloads found in namespace {s.deployment.namespace}.</div>}
      </div>
    </Panel>
  );
}

// --- spawns ---------------------------------------------------------------------

export function Spawns({ s }: { s: Snapshot }) {
  const sp = s.hub_metrics?.spawn;
  const fmt = (b: number | null) => (b == null ? ">10m" : b < 60 ? `${b}s` : `${b / 60}m`);
  const bars =
    sp?.buckets.map(([le, count], i, arr) => {
      const prev = i ? arr[i - 1][0] : 0;
      return {
        label: fmt(le),
        value: count,
        detail: le == null ? `Longer than ${fmt(prev)}` : `${fmt(prev ?? 0)} to ${fmt(le)}`,
      };
    }) ?? [];
  return (
    <Panel
      id="spawns"
      title="Spawn time"
      subtitle={
        sp ? (
          <>
            Successful spawns since the hub started · p50 <b>{duration(sp.p50)}</b> · p95 <b>{duration(sp.p95)}</b>
          </>
        ) : (
          "From jupyterhub_server_spawn_duration_seconds"
        )
      }
      className="span-5"
    >
      {sp ? (
        <>
          <Histogram bars={bars} height={190} />
          <div className="spawn-status">
            {Object.entries(sp.by_status).map(([k, v]) => (
              <span key={k}>
                <StatusDot status={k === "success" ? "ok" : "warning"} /> {k} <b>{v.toLocaleString()}</b>
              </span>
            ))}
          </div>
        </>
      ) : (
        <div className="empty">
          Hub metrics are not available. Give the dashboard's role the <code>read:metrics</code> scope.
        </div>
      )}
    </Panel>
  );
}

// --- nodes ----------------------------------------------------------------------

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

// --- servers --------------------------------------------------------------------

type SortKey = "user" | "state" | "idle" | "cpu" | "mem" | "age" | "node";

export function Servers({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  const [q, setQ] = useState("");
  const [state, setState] = useState<"all" | "running" | "spawning" | "problems">("all");
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "idle", dir: -1 });
  const cull = s.deployment.cull_timeout;

  const rows = useMemo(() => {
    const idle = (x: ServerInfo) => secondsSince(x.last_activity, now) ?? -1;
    const val: Record<SortKey, (x: ServerInfo) => number | string> = {
      user: (x) => x.user,
      state: (x) => x.state,
      idle,
      cpu: (x) => x.pod?.usage?.cpu ?? -1,
      mem: (x) => (x.pod?.usage?.memory ?? -1) / (x.pod?.limits.memory || x.pod?.requests.memory || 1),
      age: (x) => secondsSince(x.started, now) ?? -1,
      node: (x) => x.pod?.node ?? "",
    };
    return s.servers
      .filter((x) => !q || `${x.user} ${x.profile ?? ""} ${x.pod?.node ?? ""} ${x.groups.join(" ")}`.toLowerCase().includes(q.toLowerCase()))
      .filter((x) => (state === "all" ? true : state === "problems" ? !!x.pod?.reason || x.state !== "running" : x.state === state))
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
      subtitle={`${s.servers.length} servers · idle bar fills toward the ${duration(cull)} cull timeout`}
      className="span-12"
      actions={
        <div className="filters">
          <input type="search" placeholder="Filter user, profile, node…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Filter servers" />
          <div className="seg" role="group" aria-label="State">
            {(["all", "running", "spawning", "problems"] as const).map((k) => (
              <button key={k} className={state === k ? "on" : ""} onClick={() => setState(k)}>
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
              <th>Profile</th>
              {th("node", "Node")}
              {th("age", "Started", true)}
            </tr>
          </thead>
          <tbody>
            {rows.map((x) => {
              const idle = secondsSince(x.last_activity, now);
              const f = idle == null ? 0 : Math.min(1, idle / cull);
              const sev = f >= 0.8 ? "critical" : f >= 0.5 ? "warning" : "normal";
              const memLimit = x.pod?.limits.memory ?? x.pod?.requests.memory ?? null;
              return (
                <tr key={`${x.user}/${x.server_name}`}>
                  <td>
                    <span className="user">{x.user}</span>
                    {x.server_name && <span className="muted"> / {x.server_name}</span>}
                    {x.admin && <span className="tag">admin</span>}
                    {x.groups[0] && <span className="muted small"> {x.groups.join(", ")}</span>}
                  </td>
                  <td>
                    {x.pod?.reason ? (
                      <StatusDot status="warning" label={x.pod.reason} />
                    ) : x.state === "running" ? (
                      <StatusDot status="ok" label="running" />
                    ) : (
                      <StatusDot status="info" label={x.state} />
                    )}
                  </td>
                  <td className="idle-cell">
                    <div className="idle-bar" title={`Culled after ${duration(cull)} idle`}>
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
                  <td>{x.profile ?? <span className="muted">{shortImage(x.pod?.image).split(":")[0].split("/").pop()}</span>}</td>
                  <td className="mono small">{x.pod?.node ?? "–"}</td>
                  <td className="num">{ago(x.started, now)}</td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={8} className="empty">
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

// --- images ---------------------------------------------------------------------

export function Images({ s }: { s: Snapshot }) {
  const ip = s.image_pull;
  return (
    <Panel
      id="images"
      title="Image pre-pulling"
      subtitle={ip && ip.puller_desired ? `continuous-image-puller ready on ${ip.puller_ready}/${ip.puller_desired} nodes` : "Images user servers need, per user node"}
      className="span-5"
    >
      {!ip ? (
        <div className="empty">No user images found.</div>
      ) : (
        <div className="table-wrap">
          <table className="matrix">
            <thead>
              <tr>
                <th>Image</th>
                {ip.nodes.map((n) => (
                  <th key={n} className="center mono small" title={n}>
                    {n.slice(-4)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ip.images.map((img) => (
                <tr key={img}>
                  <td className="mono small" title={img}>
                    {shortImage(img)}
                  </td>
                  {ip.nodes.map((n) => {
                    const ok = ip.present[n]?.includes(img);
                    return (
                      <td key={n} className="center">
                        <span className={`cell ${ok ? "ok" : "missing"}`} title={`${n}: ${ok ? "present" : "not pulled"}`}>
                          {ok ? "✓" : "–"}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="footnote">
            ✓ present · – not pulled yet. Kubelet lists at most 50 images per node by default.
          </div>
        </div>
      )}
    </Panel>
  );
}

// --- volumes --------------------------------------------------------------------

export function Volumes({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  const [onlyOrphans, setOnlyOrphans] = useState(false);
  const userVols = s.volumes.filter((v) => v.user);
  const total = userVols.reduce((a, v) => a + (v.capacity ?? 0), 0);
  const orphans = userVols.filter((v) => v.orphaned);
  const list = (onlyOrphans ? orphans : s.volumes).slice().sort((a, b) => Number(b.orphaned) - Number(a.orphaned) || Number(b.in_use) - Number(a.in_use));
  return (
    <Panel
      id="volumes"
      title="Storage"
      subtitle={`${userVols.length} user volumes · ${bytes(total, 0)} provisioned · ${userVols.filter((v) => v.in_use).length} mounted`}
      className="span-7"
      actions={
        orphans.length > 0 && (
          <button className={`text-btn${onlyOrphans ? " on" : ""}`} onClick={() => setOnlyOrphans(!onlyOrphans)}>
            {onlyOrphans ? "Show all" : `Orphaned (${orphans.length})`}
          </button>
        )
      }
    >
      <div className="table-wrap short">
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>User</th>
              <th className="num">Size</th>
              <th>Class</th>
              <th>Status</th>
              <th className="num">Age</th>
            </tr>
          </thead>
          <tbody>
            {list.map((v) => (
              <tr key={v.name}>
                <td className="mono small">{v.name}</td>
                <td>{v.user ?? <span className="muted">–</span>}</td>
                <td className="num mono">{bytes(v.capacity, 0)}</td>
                <td className="muted small">{v.storage_class ?? "default"}</td>
                <td>
                  {v.orphaned ? (
                    <StatusDot status="warning" label="orphaned" />
                  ) : v.phase !== "Bound" ? (
                    <StatusDot status="warning" label={v.phase} />
                  ) : v.in_use ? (
                    <StatusDot status="ok" label="mounted" />
                  ) : (
                    <span className="muted">idle</span>
                  )}
                </td>
                <td className="num muted">{duration(secondsSince(v.created, now))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

// --- events ---------------------------------------------------------------------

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

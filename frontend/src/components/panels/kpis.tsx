import { ACTIVE_WINDOW_S, SPARKLINE_POINTS } from "../../constants";
import { duration, gib, pct, secondsSince } from "../../format";
import { userGpus, userMemoryRequested } from "../../insights";
import type { HistoryPoint, Snapshot } from "../../types";
import { Sparkline } from "../charts";

export function Kpis({ s, history }: { s: Snapshot; history: HistoryPoint[] }) {
  const running = s.servers.filter((x) => x.state === "running").length;
  const spawning = s.servers.filter((x) => x.state === "spawning").length;
  const now = Date.parse(s.generated_at);
  const active = s.servers.filter(
    (x) => x.state === "running" && (secondsSince(x.last_activity, now) ?? Infinity) < ACTIVE_WINDOW_S,
  ).length;
  const mem = userMemoryRequested(s.nodes);
  const ph = s.components.find((c) => c.component === "user-placeholder");
  const sp = s.hub_metrics?.spawn;
  const spark = (f: (p: HistoryPoint) => number) => history.slice(-SPARKLINE_POINTS).map(f);
  const gpu = userGpus(s.nodes);

  return (
    <div className="kpis" style={{ "--kpi-cols": gpu.allocatable ? 7 : 6 } as React.CSSProperties}>
      <Kpi label="Running servers" value={running} sub={s.total_users != null ? `of ${s.total_users} users` : undefined} spark={spark((p) => p.running)} />
      <Kpi label="Active in last 5 min" value={active} sub={running ? `${pct(active / running)} of running` : undefined} spark={spark((p) => p.active)} />
      <Kpi label="Spawning now" value={spawning} sub={sp ? `${sp.success.toLocaleString()} spawns since hub start` : undefined} />
      <Kpi label="Spawn time p50 / p95" value={sp?.p50 != null ? `${duration(sp.p50)} / ${duration(sp.p95)}` : "–"} sub={sp ? `${pct(sp.failure / Math.max(1, sp.success + sp.failure))} failed` : "hub metrics unavailable"} />
      <Kpi label="User-node memory requested" value={pct(mem.ratio)} sub={`${gib(mem.requested)} of ${gib(mem.allocatable)} GiB on ${mem.nodes} nodes`} spark={spark((p) => (p.mem_allocatable ? p.mem_requested / p.mem_allocatable : 0))} />
      {gpu.allocatable > 0 && (
        <Kpi
          label="GPUs requested"
          value={`${gpu.requested} / ${gpu.allocatable}`}
          sub={`${Math.max(0, gpu.allocatable - gpu.requested)} free on ${gpu.nodes} GPU node${gpu.nodes > 1 ? "s" : ""}`}
          spark={spark((p) => (p.gpu_allocatable ? (p.gpu_requested ?? 0) / p.gpu_allocatable : 0))}
        />
      )}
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

// Turns a snapshot into the short list of things an operator should look at.
import {
  GPU_IDLE_S,
  MAX_LISTED_BROKEN,
  MIN_SPAWNS_FOR_RATE,
  NEAR_CULL_FRACTION,
  SLOW_SPAWN_S,
  SOURCE_NAMES,
  SPAWN_FAILURE_WARNING,
  USER_MEMORY_WARNING,
} from "./constants";
import { bytes, duration, secondsSince, shortImage } from "./format";
import type { NodeInfo, ServerInfo, Snapshot } from "./types";

export type Severity = "critical" | "warning" | "info";

export interface Issue {
  severity: Severity;
  title: string;
  detail?: string;
  anchor?: string; // section id to jump to
}

export function userNodes(nodes: NodeInfo[]): NodeInfo[] {
  const labelled = nodes.filter((n) => n.purpose === "user");
  if (labelled.length) return labelled;
  const notCore = nodes.filter((n) => n.purpose !== "core");
  return notCore.length ? notCore : nodes;
}

/** Memory requested / allocatable over schedulable, ready user nodes (null if unknown). */
export function userMemoryRequested(nodes: NodeInfo[]): {
  requested: number;
  allocatable: number;
  ratio: number | null;
  nodes: number;
} {
  const un = userNodes(nodes).filter((n) => n.schedulable && n.ready);
  const allocatable = un.reduce((a, n) => a + (n.allocatable.memory ?? 0), 0);
  const requested = un.reduce((a, n) => a + (n.requested.memory ?? 0), 0);
  return { requested, allocatable, ratio: allocatable ? requested / allocatable : null, nodes: un.length };
}

/** GPUs requested / allocatable over ready user nodes that have GPUs. */
export function userGpus(nodes: NodeInfo[]): { requested: number; allocatable: number; nodes: number } {
  const gn = userNodes(nodes).filter((n) => n.ready && (n.allocatable.gpu ?? 0) > 0);
  return {
    requested: gn.reduce((a, n) => a + (n.requested.gpu ?? 0), 0),
    allocatable: gn.reduce((a, n) => a + (n.allocatable.gpu ?? 0), 0),
    nodes: gn.length,
  };
}

/** Running servers that hold GPUs and have been idle for at least GPU_IDLE_S. */
export function idleGpuServers(s: Snapshot): ServerInfo[] {
  const now = Date.parse(s.generated_at);
  return s.servers.filter(
    (x) =>
      x.state === "running" &&
      (x.pod?.requests.gpu ?? 0) > 0 &&
      (secondsSince(x.last_activity, now) ?? 0) >= GPU_IDLE_S,
  );
}

/** Idle time as a fraction of the cull timeout, or null when culling is off or unknown. */
export function cullFraction(idle: number | null, cullTimeout: number): number | null {
  return idle == null || !(cullTimeout > 0) ? null : idle / cullTimeout;
}

export function idleSeconds(lastActivity: string | null, now: number): number | null {
  return secondsSince(lastActivity, now);
}

export function issues(s: Snapshot): Issue[] {
  const now = Date.parse(s.generated_at);
  const out: Issue[] = [];

  for (const [key, src] of Object.entries(s.sources)) {
    if (!src.ok) {
      out.push({
        severity: key === "metrics_server" ? "info" : "critical",
        title: `Cannot read ${SOURCE_NAMES[key] ?? key}`,
        detail:
          key === "metrics_server"
            ? "CPU and memory usage are hidden. Install metrics-server to see them."
            : src.error ?? undefined,
      });
    } else if (src.error) {
      out.push({ severity: "info", title: `Partial access to ${SOURCE_NAMES[key] ?? key}`, detail: src.error });
    }
  }

  for (const c of s.components) {
    if (c.status === "ok") continue;
    if (c.component === "user-placeholder") continue; // reported as headroom below
    const reasons = [...new Set(c.pods.map((p) => p.reason).filter(Boolean))].join(", ");
    out.push({
      severity: c.status === "critical" ? "critical" : "warning",
      title: `${c.component}: ${c.ready}/${c.desired} ready`,
      detail: reasons || undefined,
      anchor: "components",
    });
  }

  const broken = s.servers.filter((x) => x.pod?.reason && x.state === "running");
  for (const x of broken.slice(0, MAX_LISTED_BROKEN)) {
    out.push({
      severity: "warning",
      title: `${x.user}'s server: ${x.pod!.reason}`,
      detail: `${x.pod!.restarts} restarts on ${x.pod!.node ?? "no node"}`,
      anchor: "servers",
    });
  }
  if (broken.length > MAX_LISTED_BROKEN) {
    out.push({
      severity: "warning",
      title: `${broken.length - MAX_LISTED_BROKEN} more servers with problems`,
      anchor: "servers",
    });
  }

  const orphanPods = s.servers.filter((x) => x.state === "orphaned");
  if (orphanPods.length) {
    out.push({
      severity: "warning",
      title: `${orphanPods.length} user pod${orphanPods.length > 1 ? "s" : ""} the hub does not know about`,
      detail: `Still using node capacity: ${orphanPods.map((x) => x.pod?.name ?? x.user).join(", ")}`,
      anchor: "servers",
    });
  }

  const slow = s.servers.filter((x) => {
    if (x.state !== "spawning") return false;
    const age = secondsSince(x.pod?.created ?? x.started, now);
    return age != null && age > SLOW_SPAWN_S;
  });
  if (slow.length) {
    out.push({
      severity: "warning",
      title: `${slow.length} server${slow.length > 1 ? "s" : ""} spawning for more than ${duration(SLOW_SPAWN_S)}`,
      detail: slow.map((x) => `${x.user}${x.pod?.reason ? ` (${x.pod.reason})` : ""}`).join(", "),
      anchor: "servers",
    });
  }

  const ph = s.components.find((c) => c.component === "user-placeholder");
  if (ph && ph.desired > 0 && ph.ready < ph.desired) {
    out.push({
      severity: ph.ready === 0 ? "warning" : "info",
      title: `Headroom low: ${ph.ready}/${ph.desired} user placeholders running`,
      detail: "New users will wait for the cluster autoscaler to add a node.",
      anchor: "nodes",
    });
  }

  for (const n of s.nodes) {
    if (!n.ready) out.push({ severity: "critical", title: `Node ${n.name} is not Ready`, anchor: "nodes" });
    else if (!n.schedulable)
      out.push({
        severity: "info",
        title: `Node ${n.name} is cordoned`,
        detail: `${n.user_pods} user servers still running on it`,
        anchor: "nodes",
      });
  }

  const mem = userMemoryRequested(s.nodes);
  if (mem.ratio != null && mem.ratio > USER_MEMORY_WARNING) {
    out.push({
      severity: "warning",
      title: `User nodes ${Math.round(100 * mem.ratio)}% memory requested`,
      detail: "Close to full: the next spawns may need a new node.",
      anchor: "nodes",
    });
  }

  const gpu = userGpus(s.nodes);
  const idleGpu = idleGpuServers(s);
  if (gpu.allocatable > 0 && gpu.requested >= gpu.allocatable) {
    out.push({
      severity: "warning",
      title: `All ${gpu.allocatable} GPUs are taken`,
      detail: idleGpu.length
        ? "The next GPU server will wait for a node. Some holders are idle (below)."
        : "The next GPU server will wait for a GPU node to be added.",
      anchor: "nodes",
    });
  }
  if (idleGpu.length) {
    const n = idleGpu.reduce((a, x) => a + (x.pod?.requests.gpu ?? 0), 0);
    out.push({
      severity: gpu.requested >= gpu.allocatable ? "warning" : "info",
      title: `${idleGpu.length} idle server${idleGpu.length > 1 ? "s" : ""} holding ${n} GPU${n > 1 ? "s" : ""}`,
      detail: `Idle for more than ${duration(GPU_IDLE_S)}: ${idleGpu.map((x) => x.user).join(", ")}`,
      anchor: "servers",
    });
  }

  if (s.image_pull) {
    for (const img of s.image_pull.images) {
      const missing = s.image_pull.nodes.filter((n) => !s.image_pull!.present[n]?.includes(img));
      if (missing.length) {
        out.push({
          severity: "warning",
          title: `${shortImage(img)} not pulled on ${missing.length} node${missing.length > 1 ? "s" : ""}`,
          detail: `First spawns there will be slow: ${missing.join(", ")}`,
          anchor: "images",
        });
      }
    }
  }

  const sp = s.hub_metrics?.spawn;
  if (
    sp &&
    sp.success + sp.failure > MIN_SPAWNS_FOR_RATE &&
    sp.failure / (sp.success + sp.failure) > SPAWN_FAILURE_WARNING
  ) {
    out.push({
      severity: "warning",
      title: `${Math.round((100 * sp.failure) / (sp.success + sp.failure))}% of spawns failed since the hub started`,
      anchor: "spawns",
    });
  }

  const cull = s.deployment.cull_timeout;
  const nearCull = s.servers.filter((x) => {
    const f = cullFraction(idleSeconds(x.last_activity, now), cull);
    return x.state === "running" && f != null && f > NEAR_CULL_FRACTION;
  });
  if (nearCull.length) {
    out.push({
      severity: "info",
      title: `${nearCull.length} idle server${nearCull.length > 1 ? "s" : ""} will be culled soon`,
      detail: `Idle for more than ${duration(NEAR_CULL_FRACTION * cull)} of the ${duration(cull)} cull timeout`,
      anchor: "servers",
    });
  }

  const orphans = s.volumes.filter((v) => v.orphaned);
  if (orphans.length) {
    out.push({
      severity: "info",
      title: `${orphans.length} orphaned user volume${orphans.length > 1 ? "s" : ""} (${bytes(
        orphans.reduce((a, v) => a + (v.capacity ?? 0), 0),
        0,
      )})`,
      detail: "Their users no longer exist in JupyterHub.",
      anchor: "volumes",
    });
  }

  const rank = { critical: 0, warning: 1, info: 2 };
  return out.sort((a, b) => rank[a.severity] - rank[b.severity]);
}

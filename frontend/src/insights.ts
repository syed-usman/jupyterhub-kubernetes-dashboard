// Turns a snapshot into the short list of things an operator should look at.
import { bytes, duration, secondsSince, shortImage } from "./format";
import type { NodeInfo, Snapshot } from "./types";

export type Severity = "critical" | "warning" | "info";

export interface Issue {
  severity: Severity;
  title: string;
  detail?: string;
  anchor?: string; // section id to jump to
}

const SOURCE_NAMES: Record<string, string> = {
  kubernetes: "Kubernetes API",
  hub_api: "JupyterHub API",
  hub_metrics: "JupyterHub metrics",
  metrics_server: "metrics-server",
};

export function userNodes(nodes: NodeInfo[]): NodeInfo[] {
  const labelled = nodes.filter((n) => n.purpose === "user");
  if (labelled.length) return labelled;
  const notCore = nodes.filter((n) => n.purpose !== "core");
  return notCore.length ? notCore : nodes;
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
  for (const x of broken.slice(0, 4)) {
    out.push({
      severity: "warning",
      title: `${x.user}'s server: ${x.pod!.reason}`,
      detail: `${x.pod!.restarts} restarts on ${x.pod!.node ?? "no node"}`,
      anchor: "servers",
    });
  }
  if (broken.length > 4) {
    out.push({ severity: "warning", title: `${broken.length - 4} more servers with problems`, anchor: "servers" });
  }

  const slow = s.servers.filter((x) => {
    if (x.state !== "spawning") return false;
    const age = secondsSince(x.pod?.created ?? x.started, now);
    return age != null && age > 180;
  });
  if (slow.length) {
    out.push({
      severity: "warning",
      title: `${slow.length} server${slow.length > 1 ? "s" : ""} spawning for more than 3 minutes`,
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

  const un = userNodes(s.nodes).filter((n) => n.schedulable && n.ready);
  const alloc = un.reduce((a, n) => a + (n.allocatable.memory ?? 0), 0);
  const req = un.reduce((a, n) => a + (n.requested.memory ?? 0), 0);
  if (alloc && req / alloc > 0.9) {
    out.push({
      severity: "warning",
      title: `User nodes ${Math.round((100 * req) / alloc)}% memory requested`,
      detail: "Close to full: the next spawns may need a new node.",
      anchor: "nodes",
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
  if (sp && sp.success + sp.failure > 20 && sp.failure / (sp.success + sp.failure) > 0.05) {
    out.push({
      severity: "warning",
      title: `${Math.round((100 * sp.failure) / (sp.success + sp.failure))}% of spawns failed since the hub started`,
      anchor: "spawns",
    });
  }

  const nearCull = s.servers.filter((x) => {
    const idle = idleSeconds(x.last_activity, now);
    return x.state === "running" && idle != null && idle > 0.8 * s.deployment.cull_timeout;
  });
  if (nearCull.length) {
    out.push({
      severity: "info",
      title: `${nearCull.length} idle server${nearCull.length > 1 ? "s" : ""} will be culled soon`,
      detail: `Idle for more than ${duration(0.8 * s.deployment.cull_timeout)} of the ${duration(s.deployment.cull_timeout)} cull timeout`,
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

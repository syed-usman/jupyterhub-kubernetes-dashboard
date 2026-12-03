import { duration, secondsSince, shortImage } from "../../format";
import type { Snapshot } from "../../types";
import { Histogram, Panel, StatusDot } from "../charts";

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
  const fmt = (b: number) => (b < 60 ? `${b}s` : `${+(b / 60).toFixed(1)}m`);
  const bars =
    sp?.buckets.map(([le, count], i, arr) => {
      const prev = (i ? arr[i - 1][0] : 0) ?? 0;
      return {
        label: le == null ? `>${fmt(prev)}` : fmt(le),
        value: count,
        detail: le == null ? `Longer than ${fmt(prev)}` : `${fmt(prev)} to ${fmt(le)}`,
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
          <Histogram bars={bars} height={190} label="Successful spawns by duration" />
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

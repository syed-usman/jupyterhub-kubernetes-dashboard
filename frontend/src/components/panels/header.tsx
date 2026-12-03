import { STATIC_DEMO } from "../../api";
import { SOURCE_LABELS } from "../../constants";
import { clock, duration } from "../../format";
import type { Me, Snapshot } from "../../types";
import { StatusDot } from "../charts";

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
            <Chip k="cull" v={d.cull_timeout > 0 ? duration(d.cull_timeout) : "off"} />
          </div>
        </div>
      </div>
      <div className="top-right">
        <div className="sources" aria-label="Data sources">
          {Object.entries(SOURCE_LABELS).map(([k, label]) => {
            const src = s.sources[k];
            if (!src) return null;
            const status = !src.ok ? "critical" : src.error ? "warning" : "ok";
            const text = !src.ok ? "unavailable" : src.error ? "partial" : "OK";
            return (
              <span key={k} className={`source ${src.ok ? "ok" : "bad"}`} title={src.error ?? "OK"}>
                <StatusDot status={status} />
                {label}
                <span className="sr-only">
                  : {text}
                  {src.error ? ` (${src.error})` : ""}
                </span>
              </span>
            );
          })}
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

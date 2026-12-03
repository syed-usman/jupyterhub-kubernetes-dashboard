import { Component, useEffect, useState, type ErrorInfo, type ReactNode } from "react";
import { STATIC_DEMO, useDashboardData, useNow } from "./api";
import { STALE_AFTER_MS } from "./constants";
import {
  ActivityChart,
  Attention,
  CapacityCharts,
  Components,
  Events,
  Header,
  Images,
  Kpis,
  Nodes,
  Servers,
  Spawns,
  Volumes,
} from "./components/sections";

function initialTheme(): string {
  try {
    const saved = localStorage.getItem("jhdash-theme");
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    /* storage unavailable */
  }
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/** Keeps one broken panel from blanking the whole page. */
class Boundary extends Component<{ name: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`Panel "${this.props.name}" failed to render`, error, info.componentStack);
  }
  render() {
    if (this.state.failed) {
      return (
        <section className="panel span-12" role="alert">
          <div className="empty">The {this.props.name} panel could not be shown. Reload the page to try again.</div>
        </section>
      );
    }
    return this.props.children;
  }
}

export default function App() {
  const { snapshot, history, me, error, warmingUp, lastFetch } = useDashboardData();
  const [theme, setTheme] = useState(initialTheme);
  const now = useNow();

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("jhdash-theme", theme);
    } catch {
      /* storage unavailable */
    }
  }, [theme]);

  if (!snapshot) {
    return (
      <div className="loading" role="status" aria-live="polite">
        {!error && <div className="loading-ring" aria-hidden />}
        <div>
          {error ? `Could not load data: ${error}` : warmingUp ? "Collecting the first snapshot…" : "Loading…"}
        </div>
      </div>
    );
  }

  const stale = !STATIC_DEMO && lastFetch != null && now - lastFetch > STALE_AFTER_MS;
  const panels: [string, ReactNode][] = [
    ["Needs attention", <Attention s={snapshot} />],
    ["user servers chart", <ActivityChart history={history} />],
    ["capacity", <CapacityCharts history={history} />],
    ["components", <Components s={snapshot} />],
    ["spawn time", <Spawns s={snapshot} />],
    ["nodes", <Nodes s={snapshot} />],
    ["user servers", <Servers s={snapshot} />],
    ["image pre-pulling", <Images s={snapshot} />],
    ["storage", <Volumes s={snapshot} />],
    ["events", <Events s={snapshot} />],
  ];

  return (
    <div className="app">
      <Header
        s={snapshot}
        me={me}
        theme={theme}
        onTheme={() => setTheme(theme === "dark" ? "light" : "dark")}
        stale={stale}
      />
      <div aria-live="polite">
        {error && <div className="banner">Showing the last good data. {error}</div>}
        {stale && !error && <div className="banner">No new data for over a minute. Showing the last snapshot.</div>}
      </div>
      {STATIC_DEMO && (
        <div className="banner info">
          This is a live demo with a simulated Zero to JupyterHub deployment.{" "}
          <a href="https://github.com/syed-usman/jupyterhub-kubernetes-dashboard#install">Install it on your own hub →</a>
        </div>
      )}
      <Boundary name="summary">
        <Kpis s={snapshot} history={history} />
      </Boundary>
      <main className="grid">
        {panels.map(([name, el]) => (
          <Boundary key={name} name={name}>
            {el}
          </Boundary>
        ))}
      </main>
      <footer className="foot">
        JupyterHub Kubernetes Dashboard{me?.version ? ` ${me.version}` : ""} · read-only ·{" "}
        <a href="https://github.com/syed-usman/jupyterhub-kubernetes-dashboard">source</a>
        {me?.hub_url && (
          <>
            {" · "}
            <a href={me.hub_url}>back to JupyterHub</a>
          </>
        )}
      </footer>
    </div>
  );
}

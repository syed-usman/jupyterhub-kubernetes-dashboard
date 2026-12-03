import { useEffect, useState } from "react";
import { STATIC_DEMO, useDashboardData } from "./api";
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
  const saved = localStorage.getItem("jhdash-theme");
  if (saved === "light" || saved === "dark") return saved;
  return "dark";
}

export default function App() {
  const { snapshot, history, me, error, lastFetch } = useDashboardData();
  const [theme, setTheme] = useState(initialTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("jhdash-theme", theme);
  }, [theme]);

  if (!snapshot) {
    return (
      <div className="loading">
        <div className="loading-ring" />
        <div>{error ? `Could not load data: ${error}` : "Collecting the first snapshot…"}</div>
      </div>
    );
  }

  const stale = !STATIC_DEMO && lastFetch != null && Date.now() - lastFetch > 60_000;

  return (
    <div className="app">
      <Header s={snapshot} me={me} theme={theme} onTheme={() => setTheme(theme === "dark" ? "light" : "dark")} stale={stale} />
      {error && <div className="banner">Showing the last good data. {error}</div>}
      {STATIC_DEMO && (
        <div className="banner info">
          This is a live demo with a simulated Zero to JupyterHub deployment.{" "}
          <a href="https://github.com/syed-usman/jupyterhub-kubernetes-dashboard#install">Install it on your own hub →</a>
        </div>
      )}
      <Kpis s={snapshot} history={history} />
      <main className="grid">
        <Attention s={snapshot} />
        <ActivityChart history={history} />
        <CapacityCharts history={history} />
        <Components s={snapshot} />
        <Spawns s={snapshot} />
        <Nodes s={snapshot} />
        <Servers s={snapshot} />
        <Images s={snapshot} />
        <Volumes s={snapshot} />
        <Events s={snapshot} />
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

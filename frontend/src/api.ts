import { useEffect, useRef, useState } from "react";
import { MIN_POLL_SECONDS } from "./constants";
import type { HistoryPoint, Me, Snapshot } from "./types";

declare const __DEMO__: boolean;
export const STATIC_DEMO = __DEMO__;

/** The backend is up but has not finished its first poll yet. */
export class NotReady extends Error {}

async function getJSON<T>(url: string, timeoutMs: number): Promise<T> {
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
  let r: Response;
  try {
    r = await fetch(url, { credentials: "same-origin", signal: ctrl.signal });
  } catch (e) {
    throw new Error(ctrl.signal.aborted ? `${url} timed out` : `${url}: network error`, { cause: e });
  } finally {
    window.clearTimeout(timer);
  }
  if (r.status === 401) {
    // Session expired: reloading the page sends us through JupyterHub OAuth again.
    window.location.reload();
    throw new Error("Not logged in");
  }
  if (r.status === 503) throw new NotReady("The dashboard is collecting its first snapshot");
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(`${url}: ${r.status} ${detail}`);
  }
  return r.json() as Promise<T>;
}

function message(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export interface Data {
  snapshot: Snapshot | null;
  history: HistoryPoint[];
  me: Me | null;
  error: string | null;
  /** True until the backend has a first snapshot. */
  warmingUp: boolean;
  lastFetch: number | null;
}

export function useDashboardData(): Data {
  const [data, setData] = useState<Data>({
    snapshot: null,
    history: [],
    me: null,
    error: null,
    warmingUp: false,
    lastFetch: null,
  });
  const interval = useRef(10_000);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    let loading = false;
    let haveMe = false;
    const base = STATIC_DEMO ? "demo/" : "api/";
    const suffix = STATIC_DEMO ? ".json" : "";

    async function load() {
      if (loading) return;
      loading = true;
      const timeout = Math.max(interval.current * 2, 20_000);
      const [snap, hist, me] = await Promise.allSettled([
        getJSON<Snapshot>(`${base}snapshot${suffix}`, timeout),
        getJSON<HistoryPoint[]>(`${base}history${suffix}`, timeout),
        haveMe
          ? Promise.resolve(null)
          : STATIC_DEMO
            ? Promise.resolve<Me>({ name: null, auth: "none" })
            : getJSON<Me>("api/me", timeout),
      ]);
      loading = false;
      if (cancelled) return;

      if (me.status === "fulfilled" && me.value) {
        haveMe = true;
        if (me.value.poll_interval) interval.current = Math.max(MIN_POLL_SECONDS, me.value.poll_interval) * 1000;
      }
      const failed = [snap, hist].find((r): r is PromiseRejectedResult => r.status === "rejected");
      const warmingUp = failed?.reason instanceof NotReady;
      setData((d) => ({
        snapshot: snap.status === "fulfilled" ? snap.value : d.snapshot,
        history: hist.status === "fulfilled" ? hist.value : d.history,
        me: me.status === "fulfilled" && me.value ? me.value : d.me,
        error: failed && !warmingUp ? message(failed.reason) : null,
        warmingUp,
        lastFetch: snap.status === "fulfilled" ? Date.now() : d.lastFetch,
      }));
      schedule();
    }

    function schedule() {
      window.clearTimeout(timer);
      // Hidden tabs stop polling; they catch up as soon as they are shown again.
      if (cancelled || STATIC_DEMO || document.hidden) return;
      timer = window.setTimeout(load, interval.current);
    }

    function onVisibility() {
      if (!document.hidden) load();
    }

    load();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return data;
}

/** Re-render every `ms` so time-based labels ("stale", "3m ago") stay current. */
export function useNow(ms = 5_000): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), ms);
    return () => window.clearInterval(t);
  }, [ms]);
  return now;
}

import { useEffect, useRef, useState } from "react";
import type { HistoryPoint, Me, Snapshot } from "./types";

declare const __DEMO__: boolean;
export const STATIC_DEMO = __DEMO__;

async function getJSON<T>(url: string): Promise<T> {
  const r = await fetch(url, { credentials: "same-origin" });
  if (r.status === 401) {
    // Session expired: reloading the page sends us through JupyterHub OAuth again.
    window.location.reload();
    throw new Error("Not logged in");
  }
  if (!r.ok) throw new Error(`${url}: ${r.status} ${r.statusText}`);
  return r.json() as Promise<T>;
}

export interface Data {
  snapshot: Snapshot | null;
  history: HistoryPoint[];
  me: Me | null;
  error: string | null;
  lastFetch: number | null;
}

export function useDashboardData(): Data {
  const [data, setData] = useState<Data>({
    snapshot: null,
    history: [],
    me: null,
    error: null,
    lastFetch: null,
  });
  const interval = useRef(10_000);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    async function load(first: boolean) {
      try {
        const base = STATIC_DEMO ? "demo/" : "api/";
        const suffix = STATIC_DEMO ? ".json" : "";
        const [snapshot, history, me] = await Promise.all([
          getJSON<Snapshot>(`${base}snapshot${suffix}`),
          getJSON<HistoryPoint[]>(`${base}history${suffix}`),
          first
            ? STATIC_DEMO
              ? Promise.resolve<Me>({ name: null, auth: "none" })
              : getJSON<Me>("api/me")
            : Promise.resolve(null),
        ]);
        if (cancelled) return;
        if (me?.poll_interval) interval.current = Math.max(5, me.poll_interval) * 1000;
        setData((d) => ({ snapshot, history, me: me ?? d.me, error: null, lastFetch: Date.now() }));
      } catch (e) {
        if (!cancelled) setData((d) => ({ ...d, error: String(e) }));
      }
      if (!cancelled && !STATIC_DEMO) timer = window.setTimeout(() => load(false), interval.current);
    }
    load(true);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);

  return data;
}

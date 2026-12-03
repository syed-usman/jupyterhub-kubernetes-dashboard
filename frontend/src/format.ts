import { GiB, MiB } from "./constants";

export function bytes(n: number | null | undefined, digits = 1): string {
  if (n == null) return "–";
  if (n >= 1024 * GiB) return `${(n / (1024 * GiB)).toFixed(digits)} TiB`;
  if (n >= GiB) return `${(n / GiB).toFixed(n >= 100 * GiB ? 0 : digits)} GiB`;
  if (n >= MiB) return `${Math.round(n / MiB)} MiB`;
  return `${Math.round(n / 1024)} KiB`;
}

export function gib(n: number | null | undefined): string {
  return n == null ? "–" : (n / GiB).toFixed(n / GiB >= 100 ? 0 : 1);
}

export function cores(n: number | null | undefined): string {
  if (n == null) return "–";
  if (n < 1) return `${Math.round(n * 1000)}m`;
  return n.toFixed(n >= 10 ? 0 : 1);
}

export function pct(n: number | null | undefined): string {
  return n == null || !isFinite(n) ? "–" : `${Math.round(n * 100)}%`;
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !isFinite(seconds)) return "–";
  if (seconds > 0 && seconds < 10) return `${seconds < 0.95 ? seconds.toFixed(1) : Math.round(seconds)}s`;
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 48) return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
  return `${Math.floor(h / 24)}d`;
}

export function secondsSince(iso: string | null | undefined, now: number): number | null {
  if (!iso) return null;
  return (now - Date.parse(iso)) / 1000;
}

export function ago(iso: string | null | undefined, now: number): string {
  const s = secondsSince(iso, now);
  if (s == null) return "–";
  if (s < 45) return "just now";
  return `${duration(s)} ago`;
}

export function clock(iso: string | number): string {
  const d = typeof iso === "number" ? new Date(iso) : new Date(iso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function shortImage(ref: string | null | undefined): string {
  if (!ref) return "–";
  const noRegistry = ref.includes("/") && ref.split("/")[0].includes(".") ? ref.slice(ref.indexOf("/") + 1) : ref;
  return noRegistry;
}

export function niceMax(v: number): number {
  if (v <= 0) return 1;
  const exp = Math.pow(10, Math.floor(Math.log10(v)));
  const f = v / exp;
  const nice = f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10;
  return nice * exp;
}

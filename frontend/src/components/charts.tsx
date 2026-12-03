import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { METER_CRITICAL, METER_WARNING } from "../constants";
import { clock, niceMax } from "../format";

export function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.floor(e[0].contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

export interface Series {
  key: string;
  label: string;
  color: string; // a CSS variable reference, e.g. var(--s1)
  values: (number | null)[];
}

interface LineChartProps {
  times: number[];
  series: Series[];
  height?: number;
  format: (v: number) => string;
  reference?: { label: string; values: number[] }; // capacity line
  yMax?: number;
  /** Values are counts: ticks land on whole numbers. */
  integer?: boolean;
}

/** Multi-series line chart: one y axis, hairline grid, end labels, crosshair tooltip. */
export function LineChart({ times, series, height = 200, format, reference, yMax, integer }: LineChartProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hoverRaw, setHover] = useState<number | null>(null);
  const pad = { l: 44, r: 92, t: 10, b: 24 };
  const w = Math.max(0, width - pad.l - pad.r);
  const h = height - pad.t - pad.b;
  const n = times.length;
  // History can shrink between polls (e.g. after a backend restart): never index past it.
  const hover = hoverRaw != null && hoverRaw < n ? hoverRaw : null;

  const all = series.flatMap((s) => s.values.filter((v): v is number => v != null));
  if (reference) all.push(...reference.values.filter((v) => v != null));
  // Round tick step first (1/2/2.5/5 x 10^k), then fit the axis to whole steps.
  const top = Math.max(integer ? 1 : 1e-9, ...all) * (integer ? 1 : 1.05);
  let step = niceMax((yMax ?? top) / 4);
  if (integer) step = Math.max(1, Math.round(step));
  const max = yMax ?? Math.max(step, Math.ceil(top / step) * step);
  const x = (i: number) => (n <= 1 ? 0 : (i / (n - 1)) * w);
  const y = (v: number) => h - (v / max) * h;
  const ticks = Array.from({ length: Math.round(max / step) + 1 }, (_, i) => i * step);

  const path = (vals: (number | null)[]) => {
    let d = "";
    let pen = false;
    vals.forEach((v, i) => {
      if (v == null) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };

  // x ticks: about one every 120px, on round clock times
  const xTicks: number[] = [];
  if (n > 1 && w > 0) {
    const span = times[n - 1] - times[0];
    const want = Math.max(3, Math.floor(w / 110));
    const steps = [15, 30, 60, 120, 180, 360].map((m) => m * 60_000);
    const tz = new Date(times[0]).getTimezoneOffset() * 60_000; // align ticks to local clock
    const step = steps.find((s) => span / s <= want) ?? steps[steps.length - 1];
    for (let t = Math.ceil((times[0] - tz) / step) * step + tz; t <= times[n - 1]; t += step) xTicks.push(t);
  }
  const xOfT = (t: number) => ((t - times[0]) / (times[n - 1] - times[0] || 1)) * w;

  // end labels, nudged apart only if they would overlap
  const ends = series
    .map((s) => {
      const last = [...s.values].reverse().find((v) => v != null);
      return last == null ? null : { s, v: last, y: y(last) };
    })
    .filter((e): e is { s: Series; v: number; y: number } => e != null)
    .sort((a, b) => a.y - b.y);
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14;

  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left) / r.width) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  }

  return (
    <div className="chart" ref={ref} style={{ height }}>
      {n < 2 && <div className="chart-empty">Collecting history…</div>}
      {width > 0 && n > 1 && (
        <svg width={width} height={height} role="img" aria-label={series.map((s) => s.label).join(", ")}>
          <g transform={`translate(${pad.l},${pad.t})`}>
            {ticks.map((t) => (
              <g key={t}>
                <line className="gridline" x1={0} x2={w} y1={y(t)} y2={y(t)} />
                <text className="tick" x={-8} y={y(t)} dy="0.32em" textAnchor="end">
                  {format(t)}
                </text>
              </g>
            ))}
            <line className="axis" x1={0} x2={w} y1={h} y2={h} />
            {xTicks.map((t) => (
              <text key={t} className="tick" x={xOfT(t)} y={h + 16} textAnchor="middle">
                {clock(t)}
              </text>
            ))}
            {reference && (
              <>
                <path className="ref-line" d={path(reference.values)} />
                <text className="end-label muted" x={w + 8} y={y(reference.values[n - 1] ?? 0)} dy="0.32em">
                  {reference.label}
                </text>
              </>
            )}
            {series.map((s) => (
              <g key={s.key}>
                <path d={`${path(s.values)}`} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              </g>
            ))}
            {ends.map((e) => (
              <g key={e.s.key}>
                <circle cx={w} cy={y(e.v)} r={4} fill={e.s.color} className="ringed" />
                <text className="end-label" x={w + 10} y={e.y} dy="0.32em">
                  {format(e.v)} <tspan className="muted">{e.s.label}</tspan>
                </text>
              </g>
            ))}
            {hover != null && (
              <g pointerEvents="none">
                <line className="crosshair" x1={x(hover)} x2={x(hover)} y1={0} y2={h} />
                {series.map((s) =>
                  s.values[hover] == null ? null : (
                    <circle key={s.key} cx={x(hover)} cy={y(s.values[hover]!)} r={4} fill={s.color} className="ringed" />
                  ),
                )}
              </g>
            )}
            <rect x={0} y={0} width={w} height={h} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
          </g>
        </svg>
      )}
      {hover != null && width > 0 && (
        <div
          className="tooltip"
          style={{ left: Math.min(pad.l + x(hover) + 12, width - 190), top: pad.t + 4 }}
        >
          <div className="tooltip-title">{clock(times[hover])}</div>
          {series.map((s) => (
            <div key={s.key} className="tooltip-row">
              <span className="key-line" style={{ background: s.color }} />
              <span>{s.label}</span>
              <b>{s.values[hover] == null ? "–" : format(s.values[hover]!)}</b>
            </div>
          ))}
          {reference && (
            <div className="tooltip-row">
              <span className="key-line ref" />
              <span>{reference.label}</span>
              <b>{reference.values[hover] == null ? "–" : format(reference.values[hover])}</b>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color?: string; reference?: boolean }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <span key={i.label} className="legend-item">
          <span className={`key-line${i.reference ? " ref" : ""}`} style={i.color ? { background: i.color } : undefined} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

interface HistogramProps {
  bars: { label: string; value: number; detail: string }[];
  height?: number;
  label?: string;
}

/** Single-series column chart with per-bar hover. */
export function Histogram({ bars, height = 180, label = "Histogram" }: HistogramProps) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hoverRaw, setHover] = useState<number | null>(null);
  const hover = hoverRaw != null && hoverRaw < bars.length ? hoverRaw : null;
  const pad = { l: 40, r: 8, t: 16, b: 24 };
  const w = Math.max(0, width - pad.l - pad.r);
  const h = height - pad.t - pad.b;
  const max = niceMax(Math.max(1, ...bars.map((b) => b.value)));
  const band = bars.length ? w / bars.length : 0;
  const bw = Math.min(24, band * 0.7);
  const y = (v: number) => h - (v / max) * h;
  const r = 4;

  return (
    <div className="chart" ref={ref} style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label={label}>
          <g transform={`translate(${pad.l},${pad.t})`}>
            {[0, 0.5, 1].map((f) => (
              <g key={f}>
                <line className="gridline" x1={0} x2={w} y1={y(f * max)} y2={y(f * max)} />
                <text className="tick" x={-8} y={y(f * max)} dy="0.32em" textAnchor="end">
                  {Math.round(f * max).toLocaleString()}
                </text>
              </g>
            ))}
            {bars.map((b, i) => {
              const cx = band * i + band / 2;
              const top = y(b.value);
              const bh = h - top;
              const rr = Math.min(r, bh);
              const d =
                bh <= 0
                  ? ""
                  : `M${cx - bw / 2},${h}V${top + rr}Q${cx - bw / 2},${top} ${cx - bw / 2 + rr},${top}H${cx + bw / 2 - rr}Q${cx + bw / 2},${top} ${cx + bw / 2},${top + rr}V${h}Z`;
              return (
                <g key={b.label} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                  <rect x={band * i} y={0} width={band} height={h} fill="transparent" />
                  <path d={d} fill="var(--s1)" opacity={hover == null || hover === i ? 1 : 0.45} />
                  {(i % Math.ceil(bars.length / Math.max(1, Math.floor(w / 44))) === 0 || i === bars.length - 1) && (
                    <text className="tick" x={cx} y={h + 16} textAnchor="middle">
                      {b.label}
                    </text>
                  )}
                </g>
              );
            })}
            <line className="axis" x1={0} x2={w} y1={h} y2={h} />
          </g>
        </svg>
      )}
      <table className="sr-only">
        <caption>{label}</caption>
        <tbody>
          {bars.map((b) => (
            <tr key={b.label}>
              <th scope="row">{b.detail}</th>
              <td>{b.value}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {hover != null && (
        <div className="tooltip" style={{ left: Math.min(pad.l + band * hover + band, width - 170), top: 0 }}>
          <div className="tooltip-title">{bars[hover].detail}</div>
          <div className="tooltip-row">
            <span>Spawns</span>
            <b>{bars[hover].value.toLocaleString()}</b>
          </div>
        </div>
      )}
    </div>
  );
}

/** Horizontal meter: requested fill, optional usage tick, track in a lighter step. */
export function Meter({
  value,
  max,
  usage,
  label,
}: {
  value: number;
  max: number;
  usage?: number | null;
  label?: string;
}) {
  const f = max > 0 ? Math.min(1, value / max) : 0;
  const u = usage != null && max > 0 ? Math.min(1, usage / max) : null;
  const sev = f >= METER_CRITICAL ? "critical" : f >= METER_WARNING ? "warning" : "normal";
  return (
    <div
      className="meter"
      title={label}
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(f * 100)}
    >
      <div className={`meter-fill ${sev}`} style={{ width: `${f * 100}%` }} />
      {u != null && <div className="meter-usage" style={{ left: `calc(${u * 100}% - 1px)` }} />}
    </div>
  );
}

export function Sparkline({ values, width = 96, height = 26 }: { values: number[]; width?: number; height?: number }) {
  if (values.length < 2) return null;
  const max = Math.max(1, ...values);
  const pts = values.map((v, i) => `${((i / (values.length - 1)) * (width - 4) + 2).toFixed(1)},${(height - 3 - (v / max) * (height - 6)).toFixed(1)}`);
  const last = pts[pts.length - 1].split(",");
  return (
    <svg width={width} height={height} className="spark" aria-hidden>
      <polyline points={pts.join(" ")} fill="none" stroke="var(--spark)" strokeWidth={1.5} strokeLinejoin="round" />
      <circle cx={last[0]} cy={last[1]} r={2.5} fill="var(--s1)" />
    </svg>
  );
}

export function Panel({
  id,
  title,
  subtitle,
  actions,
  children,
  className = "",
}: {
  id?: string;
  title: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section id={id} className={`panel ${className}`}>
      <header className="panel-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <div className="panel-sub">{subtitle}</div>}
        </div>
        {actions && <div className="panel-actions">{actions}</div>}
      </header>
      {children}
    </section>
  );
}

export function StatusDot({ status, label }: { status: "ok" | "warning" | "critical" | "unknown" | "info"; label?: string }) {
  const icon = { ok: "✓", warning: "!", critical: "×", unknown: "?", info: "i" }[status];
  return (
    <span className={`status status-${status}`}>
      <span className="status-icon" aria-hidden>
        {icon}
      </span>
      {label && <span>{label}</span>}
    </span>
  );
}

import { useState } from "react";
import { GiB } from "../../constants";
import { bytes, clock, cores } from "../../format";
import type { HistoryPoint } from "../../types";
import { Legend, LineChart, Panel } from "../charts";

function TableToggle({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return (
    <button className="text-btn" onClick={() => set(!on)} aria-pressed={on}>
      {on ? "Chart" : "Table"}
    </button>
  );
}

function HistoryTable({ history, cols }: { history: HistoryPoint[]; cols: [string, (p: HistoryPoint) => string][] }) {
  const rows = history.filter((_, i) => i % Math.max(1, Math.floor(history.length / 24)) === 0 || i === history.length - 1);
  return (
    <div className="table-wrap short">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            {cols.map(([c]) => (
              <th key={c} className="num">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.reverse().map((p) => (
            <tr key={p.t}>
              <td>{clock(p.t)}</td>
              {cols.map(([c, f]) => (
                <td key={c} className="num">
                  {f(p)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ActivityChart({ history }: { history: HistoryPoint[] }) {
  const [table, setTable] = useState(false);
  const times = history.map((p) => Date.parse(p.t));
  return (
    <Panel
      title="User servers over time"
      subtitle="Running servers, and how many of them were used in the last 5 minutes"
      className="span-6"
      actions={<TableToggle on={table} set={setTable} />}
    >
      {table ? (
        <HistoryTable history={history} cols={[["Running", (p) => `${p.running}`], ["Active", (p) => `${p.active}`], ["Spawning", (p) => `${p.spawning}`]]} />
      ) : (
        <>
          <Legend items={[{ label: "Running", color: "var(--s1)" }, { label: "Active", color: "var(--s2)" }]} />
          <LineChart
            times={times}
            height={220}
            integer
            format={(v) => `${Math.round(v)}`}
            series={[
              { key: "running", label: "running", color: "var(--s1)", values: history.map((p) => p.running) },
              { key: "active", label: "active", color: "var(--s2)", values: history.map((p) => p.active) },
            ]}
          />
        </>
      )}
    </Panel>
  );
}

export function CapacityCharts({ history }: { history: HistoryPoint[] }) {
  const [table, setTable] = useState(false);
  const times = history.map((p) => Date.parse(p.t));
  return (
    <Panel
      title="User-node capacity"
      subtitle="What servers reserve (requests) and actually use, against what the user nodes can hold"
      className="span-6"
      actions={<TableToggle on={table} set={setTable} />}
    >
      {table ? (
        <HistoryTable
          history={history}
          cols={[
            ["CPU req", (p) => cores(p.cpu_requested)],
            ["CPU used", (p) => cores(p.cpu_used)],
            ["CPU alloc", (p) => cores(p.cpu_allocatable)],
            ["Mem req", (p) => bytes(p.mem_requested)],
            ["Mem used", (p) => bytes(p.mem_used)],
            ["Mem alloc", (p) => bytes(p.mem_allocatable)],
          ]}
        />
      ) : (
        <>
          <Legend items={[{ label: "Requested", color: "var(--s1)" }, { label: "Used", color: "var(--s2)" }, { label: "Allocatable", reference: true }]} />
          <div className="multiples">
            <div>
              <div className="multiple-title">CPU (cores)</div>
              <LineChart
                times={times}
                height={190}
                format={(v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1))}
                reference={{ label: "alloc", values: history.map((p) => p.cpu_allocatable) }}
                series={[
                  { key: "req", label: "req", color: "var(--s1)", values: history.map((p) => p.cpu_requested) },
                  { key: "used", label: "used", color: "var(--s2)", values: history.map((p) => p.cpu_used) },
                ]}
              />
            </div>
            <div>
              <div className="multiple-title">Memory (GiB)</div>
              <LineChart
                times={times}
                height={190}
                format={(v) => (v >= 10 ? v.toFixed(0) : v.toFixed(1))}
                reference={{ label: "alloc", values: history.map((p) => p.mem_allocatable / GiB) }}
                series={[
                  { key: "req", label: "req", color: "var(--s1)", values: history.map((p) => p.mem_requested / GiB) },
                  { key: "used", label: "used", color: "var(--s2)", values: history.map((p) => (p.mem_used == null ? null : p.mem_used / GiB)) },
                ]}
              />
            </div>
          </div>
        </>
      )}
    </Panel>
  );
}

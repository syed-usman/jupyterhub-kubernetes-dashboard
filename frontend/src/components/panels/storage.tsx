import { useState } from "react";
import { bytes, duration, secondsSince, shortImage } from "../../format";
import type { Snapshot } from "../../types";
import { Panel, StatusDot } from "../charts";

export function Images({ s }: { s: Snapshot }) {
  const ip = s.image_pull;
  return (
    <Panel
      id="images"
      title="Image pre-pulling"
      subtitle={ip && ip.puller_desired ? `continuous-image-puller ready on ${ip.puller_ready}/${ip.puller_desired} nodes` : "Images user servers need, per user node"}
      className="span-5"
    >
      {!ip ? (
        <div className="empty">No user images found.</div>
      ) : (
        <div className="table-wrap">
          <table className="matrix">
            <thead>
              <tr>
                <th>Image</th>
                {ip.nodes.map((n) => (
                  <th key={n} className="center mono small" title={n}>
                    {n.slice(-4)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ip.images.map((img) => (
                <tr key={img}>
                  <td className="mono small" title={img}>
                    {shortImage(img)}
                  </td>
                  {ip.nodes.map((n) => {
                    const ok = ip.present[n]?.includes(img);
                    return (
                      <td key={n} className="center">
                        <span className={`cell ${ok ? "ok" : "missing"}`} title={`${n}: ${ok ? "present" : "not pulled"}`}>
                          {ok ? "✓" : "–"}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="footnote">
            ✓ present · – not pulled yet. Kubelet lists at most 50 images per node by default.
          </div>
        </div>
      )}
    </Panel>
  );
}

// --- volumes --------------------------------------------------------------------

export function Volumes({ s }: { s: Snapshot }) {
  const now = Date.parse(s.generated_at);
  const [onlyOrphans, setOnlyOrphans] = useState(false);
  const userVols = s.volumes.filter((v) => v.user);
  const total = userVols.reduce((a, v) => a + (v.capacity ?? 0), 0);
  const orphans = userVols.filter((v) => v.orphaned);
  const list = (onlyOrphans ? orphans : s.volumes).slice().sort((a, b) => Number(b.orphaned) - Number(a.orphaned) || Number(b.in_use) - Number(a.in_use));
  return (
    <Panel
      id="volumes"
      title="Storage"
      subtitle={`${userVols.length} user volumes · ${bytes(total, 0)} provisioned · ${userVols.filter((v) => v.in_use).length} mounted`}
      className="span-7"
      actions={
        orphans.length > 0 && (
          <button className={`text-btn${onlyOrphans ? " on" : ""}`} onClick={() => setOnlyOrphans(!onlyOrphans)}>
            {onlyOrphans ? "Show all" : `Orphaned (${orphans.length})`}
          </button>
        )
      }
    >
      <div className="table-wrap short">
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>User</th>
              <th className="num">Size</th>
              <th>Class</th>
              <th>Status</th>
              <th className="num">Age</th>
            </tr>
          </thead>
          <tbody>
            {list.map((v) => (
              <tr key={v.name}>
                <td className="mono small">{v.name}</td>
                <td>{v.user ?? <span className="muted">–</span>}</td>
                <td className="num mono">{bytes(v.capacity, 0)}</td>
                <td className="muted small">{v.storage_class ?? "default"}</td>
                <td>
                  {v.orphaned ? (
                    <StatusDot status="warning" label="orphaned" />
                  ) : v.phase !== "Bound" ? (
                    <StatusDot status="warning" label={v.phase} />
                  ) : v.in_use ? (
                    <StatusDot status="ok" label="mounted" />
                  ) : (
                    <span className="muted">idle</span>
                  )}
                </td>
                <td className="num muted">{duration(secondsSince(v.created, now))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

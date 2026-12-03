import { describe, expect, it } from "vitest";
import { GiB } from "./constants";
import { bytes, cores, duration, niceMax, pct } from "./format";
import { cullFraction, idleGpuServers, issues, userGpus, userMemoryRequested, userNodes } from "./insights";
import type { NodeInfo, ServerInfo, Snapshot } from "./types";

const NOW = "2026-12-03T10:00:00Z";
const minutesAgo = (m: number) => new Date(Date.parse(NOW) - m * 60_000).toISOString();

function node(name: string, purpose: NodeInfo["purpose"], over: Partial<NodeInfo> = {}): NodeInfo {
  return {
    name,
    pool: null,
    purpose,
    instance_type: null,
    zone: null,
    ready: true,
    schedulable: true,
    kubelet_version: null,
    created: null,
    allocatable: { cpu: 4, memory: 16 * GiB },
    requested: { cpu: 1, memory: 4 * GiB },
    usage: null,
    pods_allocatable: 110,
    pods_total: 5,
    user_pods: 2,
    placeholder_pods: 0,
    images: [],
    ...over,
  };
}

function server(user: string, over: Partial<ServerInfo> = {}): ServerInfo {
  return {
    user,
    server_name: "",
    admin: false,
    groups: [],
    state: "running",
    started: minutesAgo(90),
    last_activity: minutesAgo(1),
    profile: null,
    pod: null,
    volume: null,
    ...over,
  };
}

function snapshot(over: Partial<Snapshot> = {}): Snapshot {
  return {
    generated_at: NOW,
    demo: false,
    deployment: {
      namespace: "jhub",
      release: "jhub",
      chart_version: "4.4.5",
      hub_version: "5.5.5",
      kubernetes_version: "v1.33.0",
      cull_timeout: 3600,
    },
    sources: { kubernetes: { ok: true, error: null }, hub_api: { ok: true, error: null } },
    total_users: 3,
    servers: [],
    components: [],
    nodes: [node("core-1", "core"), node("user-1", "user")],
    image_pull: null,
    volumes: [],
    hub_metrics: null,
    events: [],
    ...over,
  };
}

describe("GPUs", () => {
  const gpuNode = (requested: number) =>
    node("gpu-1", "user", {
      allocatable: { cpu: 24, memory: 96 * GiB, gpu: 2 },
      requested: { cpu: 4, memory: 32 * GiB, gpu: requested },
    });
  const gpuServer = (user: string, idleMinutes: number) =>
    server(user, {
      last_activity: minutesAgo(idleMinutes),
      pod: {
        name: `jupyter-${user}`,
        phase: "Running",
        ready: true,
        restarts: 0,
        node: "gpu-1",
        created: minutesAgo(120),
        image: "pytorch",
        reason: null,
        requests: { cpu: 2, memory: 16 * GiB, gpu: 1 },
        limits: { cpu: 8, memory: 32 * GiB, gpu: 1 },
        usage: null,
      },
    });

  it("counts GPUs on user nodes only", () => {
    expect(userGpus([node("core-1", "core"), gpuNode(1)])).toEqual({ requested: 1, allocatable: 2, nodes: 1 });
    expect(userGpus([node("user-1", "user")]).allocatable).toBe(0);
  });

  it("warns when every GPU is taken and names idle holders", () => {
    const s = snapshot({ nodes: [gpuNode(2)], servers: [gpuServer("ana", 45), gpuServer("ben", 2)] });
    expect(idleGpuServers(s).map((x) => x.user)).toEqual(["ana"]);
    const titles = issues(s).map((i) => i.title);
    expect(titles).toContain("All 2 GPUs are taken");
    expect(titles).toContain("1 idle server holding 1 GPU");
  });

  it("stays quiet without GPUs or when there is room", () => {
    expect(issues(snapshot()).some((i) => i.title.includes("GPU"))).toBe(false);
    const s = snapshot({ nodes: [gpuNode(1)], servers: [gpuServer("ben", 2)] });
    expect(issues(s).some((i) => i.title.includes("GPU"))).toBe(false);
  });
});

describe("format", () => {
  it("formats bytes, cores, percentages", () => {
    expect(bytes(null)).toBe("–");
    expect(bytes(1.5 * GiB)).toBe("1.5 GiB");
    expect(bytes(512 * 1024 ** 2)).toBe("512 MiB");
    expect(cores(0.25)).toBe("250m");
    expect(cores(2)).toBe("2.0");
    expect(pct(0.5)).toBe("50%");
    expect(pct(Infinity)).toBe("–");
    expect(pct(null)).toBe("–");
  });

  it("formats durations, including sub-second ones", () => {
    expect(duration(0.4)).toBe("0.4s");
    expect(duration(3.6)).toBe("4s");
    expect(duration(59)).toBe("59s");
    expect(duration(90 * 60)).toBe("1h 30m");
    expect(duration(3 * 86400)).toBe("3d");
    expect(duration(null)).toBe("–");
    expect(duration(NaN)).toBe("–");
  });

  it("rounds axis maxima to nice numbers", () => {
    expect(niceMax(0)).toBe(1);
    expect(niceMax(7)).toBe(10);
    expect(niceMax(0.3)).toBeCloseTo(0.5);
  });
});

describe("insights", () => {
  it("is all clear for a healthy deployment", () => {
    expect(issues(snapshot({ servers: [server("ada")] }))).toEqual([]);
  });

  it("treats a cull timeout of 0 as culling disabled", () => {
    expect(cullFraction(1000, 0)).toBeNull();
    expect(cullFraction(null, 3600)).toBeNull();
    expect(cullFraction(1800, 3600)).toBe(0.5);
    const s = snapshot({
      deployment: { ...snapshot().deployment, cull_timeout: 0 },
      servers: [server("ada", { last_activity: minutesAgo(600) })],
    });
    expect(issues(s).some((i) => i.title.includes("culled"))).toBe(false);
  });

  it("warns about servers close to being culled", () => {
    const s = snapshot({ servers: [server("ada", { last_activity: minutesAgo(55) })] });
    expect(issues(s).map((i) => i.title)).toContain("1 idle server will be culled soon");
  });

  it("reports pods the hub does not know about", () => {
    const s = snapshot({ servers: [server("ghost", { state: "orphaned" })] });
    const found = issues(s).find((i) => i.title.includes("does not know"));
    expect(found?.severity).toBe("warning");
  });

  it("flags sources that are down, most severe first", () => {
    const s = snapshot({
      sources: {
        kubernetes: { ok: true, error: null },
        metrics_server: { ok: false, error: "404" },
        hub_api: { ok: false, error: "connection refused" },
      },
    });
    const list = issues(s);
    expect(list[0]).toMatchObject({ severity: "critical", title: "Cannot read JupyterHub API" });
    expect(list.at(-1)?.severity).toBe("info");
  });

  it("measures user-node memory on schedulable, ready user nodes only", () => {
    const nodes = [
      node("core-1", "core", { requested: { cpu: 1, memory: 15 * GiB } }),
      node("user-1", "user", { requested: { cpu: 1, memory: 15 * GiB } }),
      node("user-2", "user", { schedulable: false }),
    ];
    const m = userMemoryRequested(nodes);
    expect(m.nodes).toBe(1);
    expect(m.ratio).toBeCloseTo(15 / 16);
    expect(issues(snapshot({ nodes })).some((i) => i.title.startsWith("User nodes 94%"))).toBe(true);
  });

  it("uses all non-core nodes when nobody labels user nodes", () => {
    expect(userNodes([node("a", "core"), node("b", "any")]).map((n) => n.name)).toEqual(["b"]);
    expect(userNodes([node("a", "core")]).map((n) => n.name)).toEqual(["a"]);
  });
});

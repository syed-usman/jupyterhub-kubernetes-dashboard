"""How the dashboard's per-poll work scales with the size of the hub and the cluster.

Builds synthetic raw API data (users, user pods, volumes, events, and pods from other
teams on the same nodes), then measures what one poll costs the dashboard process: turning
raw objects into a snapshot, serialising it for the browser, rendering /metrics, and the
memory all of that needs. It does not measure the Kubernetes or hub API calls themselves.

    backend/.venv/bin/python scripts/benchmark.py
"""

from __future__ import annotations

import gc
import json
import time
import tracemalloc
from datetime import UTC, datetime, timedelta

from prometheus_client import generate_latest

from jupyterhub_k8s_dashboard import prom
from jupyterhub_k8s_dashboard.k8s import ClusterRaw, slim_pod
from jupyterhub_k8s_dashboard.models import SourceStatus
from jupyterhub_k8s_dashboard.snapshot import build_snapshot, history_point

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
IMG = "quay.io/jupyterhub/k8s-singleuser-sample:4.4.5"
PODS_PER_NODE = 30  # user servers per user node


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def pod(name: str, ns: str, node: str, component: str | None, ann: dict | None = None) -> dict:
    return {
        "metadata": {
            "name": name,
            "namespace": ns,
            "labels": {"component": component} if component else {"app": "other"},
            "annotations": ann or {},
            "creationTimestamp": iso(NOW - timedelta(hours=2)),
        },
        "spec": {
            "nodeName": node,
            "containers": [
                {
                    "name": "c",
                    "image": IMG,
                    "resources": {
                        "requests": {"cpu": "250m", "memory": "1Gi"},
                        "limits": {"cpu": "2", "memory": "4Gi"},
                    },
                    # Pods elsewhere carry env and commands; the dashboard drops them.
                    "env": [{"name": f"VAR_{i}", "value": "x" * 40} for i in range(20)],
                }
            ],
        },
        "status": {
            "phase": "Running",
            "containerStatuses": [{"ready": True, "restartCount": 0, "state": {"running": {}}}],
        },
    }


def node(name: str, purpose: str) -> dict:
    return {
        "metadata": {"name": name, "labels": {"hub.jupyter.org/node-purpose": purpose}},
        "spec": {},
        "status": {
            "allocatable": {"cpu": "16", "memory": "64Gi", "pods": "110"},
            "conditions": [{"type": "Ready", "status": "True"}],
            "images": [{"names": [IMG]}],
        },
    }


def scenario(users: int, running: int, foreign_pods: int) -> tuple[ClusterRaw, list[dict]]:
    user_nodes = max(1, running // PODS_PER_NODE)
    nodes = [node("core-0", "core")] + [node(f"user-{i}", "user") for i in range(user_nodes)]
    pods, hub_users, pvcs = [], [], []
    for i in range(users):
        name = f"user{i:05d}"
        servers = {}
        if i < running:
            pods.append(
                pod(
                    f"jupyter-{name}",
                    "jhub",
                    f"user-{i % user_nodes}",
                    "singleuser-server",
                    {"hub.jupyter.org/username": name, "hub.jupyter.org/servername": ""},
                )
            )
            servers[""] = {
                "name": "",
                "ready": True,
                "started": iso(NOW - timedelta(hours=1)),
                "last_activity": iso(NOW - timedelta(minutes=i % 60)),
            }
        hub_users.append({"name": name, "admin": False, "groups": [], "servers": servers})
        pvcs.append(
            {
                "metadata": {
                    "name": f"claim-{name}",
                    "annotations": {"hub.jupyter.org/username": name},
                    "creationTimestamp": iso(NOW - timedelta(days=3)),
                },
                "spec": {"resources": {"requests": {"storage": "10Gi"}}},
                "status": {"phase": "Bound", "capacity": {"storage": "10Gi"}},
            }
        )
    for c in ("hub", "proxy"):
        pods.append(pod(f"{c}-0", "jhub", "core-0", c))
    # Other teams' pods on the same nodes, as listed cluster-wide and slimmed.
    others = [
        pod(f"other-{i}", f"team-{i % 40}", nodes[i % len(nodes)]["metadata"]["name"], None)
        for i in range(foreign_pods)
    ]
    events = [
        {
            "type": "Normal",
            "reason": "Started",
            "message": "Started container notebook",
            "involvedObject": {"kind": "Pod", "name": f"jupyter-user{i:05d}"},
            "lastTimestamp": iso(NOW - timedelta(minutes=i % 100)),
            "count": 1,
        }
        for i in range(min(users, 1000))
    ]
    raw = ClusterRaw(
        pods=pods,
        node_pods=[slim_pod(p) for p in pods + others],
        nodes=nodes,
        pvcs=pvcs,
        events=events,
    )
    return raw, hub_users


def measure(users: int, running: int, foreign: int) -> dict:
    raw, hub_users = scenario(users, running, foreign)
    sources = {k: SourceStatus(ok=True) for k in ("kubernetes", "hub_api", "hub_metrics")}

    def poll():  # noqa: ANN202
        snap = build_snapshot(
            raw=raw,
            namespace="jhub",
            cull_timeout=3600,
            hub_users=hub_users,
            hub_version="5.5.5",
            hub_metrics=None,
            sources=sources,
            now=NOW,
        )
        history_point(snap)
        return snap

    poll()  # warm-up, like every poll after the first
    gc.collect()
    t0 = time.perf_counter()
    snap = poll()
    t_snap = time.perf_counter() - t0
    t0 = time.perf_counter()
    body = snap.model_dump_json()
    t_json = time.perf_counter() - t0
    t0 = time.perf_counter()
    generate_latest(prom.registry(lambda s=snap: s))
    t_metrics = time.perf_counter() - t0
    # Memory in a separate pass: tracing slows everything down several times.
    del snap
    gc.collect()
    tracemalloc.start()
    poll().model_dump_json()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "users": users,
        "running": running,
        "nodes": len(raw.nodes),
        "foreign pods": foreign,
        "snapshot ms": round(1000 * t_snap),
        "json ms": round(1000 * t_json),
        "/metrics ms": round(1000 * t_metrics),
        "payload KiB": round(len(body) / 1024),
        "gzip KiB": round(len(__import__("gzip").compress(body.encode())) / 1024),
        "peak MiB": round(peak / 2**20, 1),
    }


def main() -> None:
    rows = [
        measure(200, 60, 500),
        measure(1000, 300, 2000),
        measure(5000, 1000, 5000),
        measure(20000, 3000, 10000),
    ]
    keys = list(rows[0])
    print("| " + " | ".join(keys) + " |")
    print("|" + "---|" * len(keys))
    for r in rows:
        print("| " + " | ".join(f"{r[k]:,}" for k in keys) + " |")
    print()
    print(json.dumps(rows))


if __name__ == "__main__":
    main()

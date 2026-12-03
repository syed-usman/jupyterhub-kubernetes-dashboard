from datetime import UTC, datetime, timedelta

from jupyterhub_k8s_dashboard.k8s import ClusterRaw
from jupyterhub_k8s_dashboard.models import SourceStatus
from jupyterhub_k8s_dashboard.snapshot import (
    build_snapshot,
    history_point,
    normalize_image,
)

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=UTC)
IMG = "quay.io/jupyterhub/k8s-singleuser-sample:4.4.5"


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def pod(
    name,
    component,
    node="user-1",
    ready=True,
    phase="Running",
    ann=None,
    req=("500m", "1Gi"),
    waiting=None,
    claim=None,
    restarts=0,
):
    state = {"running": {}} if ready else {"waiting": {"reason": waiting or "ContainerCreating"}}
    spec = {
        "nodeName": node,
        "containers": [
            {
                "name": "c",
                "image": IMG,
                "resources": {
                    "requests": {"cpu": req[0], "memory": req[1]},
                    "limits": {"memory": "2Gi"},
                },
            }
        ],
    }
    if claim:
        spec["volumes"] = [{"name": "home", "persistentVolumeClaim": {"claimName": claim}}]
    return {
        "metadata": {
            "name": name,
            "labels": {"component": component},
            "annotations": ann or {},
            "creationTimestamp": iso(NOW - timedelta(hours=1)),
        },
        "spec": spec,
        "status": {
            "phase": phase,
            "containerStatuses": [{"ready": ready, "restartCount": restarts, "state": state}],
        },
    }


def node(name, purpose, images=()):
    return {
        "metadata": {
            "name": name,
            "labels": {
                "hub.jupyter.org/node-purpose": purpose,
                "cloud.google.com/gke-nodepool": f"{purpose}-pool",
            },
        },
        "spec": {},
        "status": {
            "allocatable": {"cpu": "4", "memory": "16Gi", "pods": "110"},
            "conditions": [{"type": "Ready", "status": "True"}],
            "images": [
                {"names": [f"docker.io/library/{i}" if "/" not in i else i]} for i in images
            ],
        },
    }


def make_raw():
    pods = [
        pod("hub-abc", "hub", node="core-1"),
        pod(
            "proxy-abc", "proxy", node="core-1", ready=False, waiting="CrashLoopBackOff", restarts=3
        ),
        pod(
            "jupyter-alice",
            "singleuser-server",
            ann={"hub.jupyter.org/username": "alice", "hub.jupyter.org/servername": ""},
            claim="claim-alice",
        ),
        pod(
            "jupyter-bob",
            "singleuser-server",
            node="user-2",
            ready=False,
            phase="Pending",
            ann={"hub.jupyter.org/username": "bob", "hub.jupyter.org/servername": ""},
        ),
        pod("user-placeholder-0", "user-placeholder", node=None, ready=False, phase="Pending"),
    ]
    puller = {
        "metadata": {
            "name": "continuous-image-puller",
            "labels": {"component": "continuous-image-puller"},
        },
        "spec": {
            "template": {
                "spec": {
                    "initContainers": [
                        {"name": "image-pull-metadata-block", "image": "busybox"},
                        {"name": "image-pull-singleuser", "image": IMG},
                    ],
                    "containers": [{"name": "pause", "image": "registry.k8s.io/pause:3.10"}],
                }
            }
        },
        "status": {"desiredNumberScheduled": 2, "numberReady": 2},
    }
    hub_dep = {
        "metadata": {
            "name": "hub",
            "labels": {"component": "hub", "release": "jhub", "chart": "jupyterhub-4.4.5"},
        },
        "spec": {"replicas": 1, "template": {"spec": {"containers": [{"image": "k8s-hub:4.4.5"}]}}},
        "status": {"readyReplicas": 1},
    }
    proxy_dep = {
        "metadata": {"name": "proxy", "labels": {"component": "proxy"}},
        "spec": {"replicas": 1, "template": {"spec": {"containers": [{"image": "chp:5"}]}}},
        "status": {},
    }
    pvcs = [
        {
            "metadata": {
                "name": "claim-alice",
                "labels": {"component": "singleuser-storage"},
                "annotations": {"hub.jupyter.org/username": "alice"},
            },
            "spec": {"storageClassName": "standard"},
            "status": {"phase": "Bound", "capacity": {"storage": "10Gi"}},
        },
        {
            "metadata": {
                "name": "claim-ghost",
                "labels": {"component": "singleuser-storage"},
                "annotations": {"hub.jupyter.org/username": "ghost"},
            },
            "spec": {},
            "status": {"phase": "Bound", "capacity": {"storage": "10Gi"}},
        },
        {
            "metadata": {"name": "hub-db-dir", "labels": {"component": "hub"}},
            "spec": {},
            "status": {"phase": "Bound", "capacity": {"storage": "1Gi"}},
        },
    ]
    events = [
        {
            "type": "Warning",
            "reason": "BackOff",
            "message": "restarting",
            "lastTimestamp": iso(NOW - timedelta(minutes=5)),
            "involvedObject": {"kind": "Pod", "name": "proxy-abc"},
        },
        {
            "type": "Normal",
            "reason": "Old",
            "message": "ancient",
            "lastTimestamp": iso(NOW - timedelta(days=1)),
            "involvedObject": {"kind": "Pod", "name": "x"},
        },
    ]
    return ClusterRaw(
        pods=pods,
        node_pods=pods,
        nodes=[node("core-1", "core"), node("user-1", "user", [IMG]), node("user-2", "user")],
        pvcs=pvcs,
        events=events,
        deployments=[hub_dep, proxy_dep],
        daemonsets=[puller],
        pod_metrics=[
            {
                "metadata": {"name": "jupyter-alice"},
                "containers": [{"usage": {"cpu": "250m", "memory": "512Mi"}}],
            }
        ],
        node_metrics=[{"metadata": {"name": "user-1"}, "usage": {"cpu": "1", "memory": "4Gi"}}],
        version="v1.33.0",
    )


HUB_USERS = [
    {
        "name": "alice",
        "admin": True,
        "groups": ["staff"],
        "servers": {
            "": {
                "ready": True,
                "pending": None,
                "started": iso(NOW - timedelta(hours=1)),
                "last_activity": iso(NOW - timedelta(minutes=2)),
                "user_options": {"profile": "large"},
            }
        },
    },
    {"name": "bob", "servers": {"": {"ready": False, "pending": "spawn"}}},
    {"name": "carol", "servers": {}},
]


def snap(hub_users=HUB_USERS):
    return build_snapshot(
        raw=make_raw(),
        namespace="jhub",
        cull_timeout=3600,
        hub_users=hub_users,
        hub_version="5.5.5",
        hub_metrics=None,
        sources={"kubernetes": SourceStatus(ok=True)},
        now=NOW,
    )


def test_deployment_info():
    s = snap()
    assert s.deployment.release == "jhub"
    assert s.deployment.chart_version == "4.4.5"
    assert s.total_users == 3


def test_servers_joined_with_pods():
    s = snap()
    by_user = {x.user: x for x in s.servers}
    assert set(by_user) == {"alice", "bob"}
    alice = by_user["alice"]
    assert alice.state == "running"
    assert alice.profile == "large"
    assert alice.volume == "claim-alice"
    assert alice.pod and alice.pod.usage and alice.pod.usage.cpu == 0.25
    assert alice.pod.requests.memory == 1024**3
    assert by_user["bob"].state == "spawning"


def test_servers_fallback_without_hub():
    s = snap(hub_users=None)
    assert {x.user for x in s.servers} == {"alice", "bob"}
    assert s.total_users is None
    assert not any(v.orphaned for v in s.volumes)  # can't know without the hub


def test_components():
    s = snap()
    comps = {c.component: c for c in s.components}
    assert [c.component for c in s.components][:2] == ["hub", "proxy"]
    assert comps["hub"].status == "ok"
    assert comps["proxy"].status == "critical"
    assert comps["proxy"].pods[0].reason == "CrashLoopBackOff"
    assert comps["user-placeholder"].kind == "Pods"
    assert comps["user-placeholder"].status == "warning"
    assert "singleuser-server" not in comps


def test_nodes():
    s = snap()
    nodes = {n.name: n for n in s.nodes}
    assert [n.purpose for n in s.nodes] == ["core", "user", "user"]
    assert nodes["user-1"].user_pods == 1
    assert nodes["user-1"].requested.cpu == 0.5
    assert nodes["user-1"].allocatable.cpu == 4
    assert nodes["user-1"].usage.memory == 4 * 1024**3
    assert nodes["user-1"].pool == "user-pool"


def test_image_pull_matrix():
    s = snap()
    ip = s.image_pull
    assert ip.images == [IMG]  # metadata-block helper excluded
    assert ip.nodes == ["user-1", "user-2"]  # only user nodes
    assert ip.present == {"user-1": [IMG], "user-2": []}


def test_volumes():
    s = snap()
    vols = {v.name: v for v in s.volumes}
    assert vols["claim-ghost"].orphaned
    assert not vols["claim-alice"].orphaned
    assert vols["claim-alice"].in_use
    assert vols["hub-db-dir"].user is None and not vols["hub-db-dir"].orphaned
    assert vols["claim-alice"].capacity == 10 * 1024**3


def test_events_window():
    s = snap()
    assert [e.reason for e in s.events] == ["BackOff"]


def test_history_point():
    p = history_point(snap())
    assert p.running == 1
    assert p.spawning == 1
    assert p.active == 1
    assert p.cpu_allocatable == 8  # user nodes only
    assert p.cpu_used == 1


def test_normalize_image():
    assert normalize_image("docker.io/library/python:3") == "python:3"
    assert normalize_image("docker.io/jupyter/x:1") == "jupyter/x:1"
    assert normalize_image("quay.io/a/b:1") == "quay.io/a/b:1"

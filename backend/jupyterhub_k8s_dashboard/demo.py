"""A simulated Zero to JupyterHub deployment.

It produces the same raw inputs the real collector reads (Kubernetes objects, the hub's
user list, the hub's Prometheus metrics) and runs them through the real assembly code,
so the demo exercises exactly the code paths a live cluster does. Load follows a
teaching day: quiet at night, a morning and an afternoon session.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import Settings
from .hub import parse_hub_metrics
from .k8s import ClusterRaw
from .models import HistoryPoint, Snapshot, SourceStatus
from .snapshot import build_snapshot, history_point

NS = "jhub"
GI = 1024**3
FIRST = [
    "ada",
    "alan",
    "amara",
    "ben",
    "chen",
    "dana",
    "elif",
    "farah",
    "gus",
    "hana",
    "ines",
    "jon",
    "kemal",
    "lena",
    "malik",
    "nora",
    "omar",
    "priya",
    "quinn",
    "rosa",
    "sami",
    "tara",
    "uma",
    "vik",
    "wen",
    "xavi",
    "yara",
    "zoe",
    "lucas",
    "mira",
    "noah",
    "olga",
    "pablo",
    "ravi",
    "sofia",
    "theo",
    "ugo",
    "vera",
    "wanda",
    "yusuf",
    "aiko",
    "bruno",
    "carla",
    "dev",
    "emil",
    "fatima",
    "goran",
    "hugo",
    "ivy",
    "jasper",
    "kira",
    "leo",
    "maya",
    "nils",
    "oona",
    "petra",
    "raj",
    "sven",
    "tess",
    "ali",
]
LAST = "abcdefghijklmnoprstvwz"
IMG_DEFAULT = "quay.io/jupyterhub/k8s-singleuser-sample:4.4.5"
IMG_SCIPY = "quay.io/jupyter/scipy-notebook:2026-11-30"
IMG_R = "quay.io/jupyter/r-notebook:2026-11-30"
IMG_GPU = "quay.io/jupyter/pytorch-notebook:cuda12-2026-11-30"
PROFILES = {  # slug: (image, cpu request, mem request, cpu limit, mem limit)
    "standard": (IMG_DEFAULT, 0.25, 2 * GI, 2, 4 * GI),
    "datascience": (IMG_SCIPY, 0.5, 4 * GI, 4, 8 * GI),
    "r": (IMG_R, 0.25, 2 * GI, 2, 4 * GI),
    "gpu": (IMG_GPU, 2, 16 * GI, 8, 32 * GI),
}
GPU_PROFILES = {"gpu": 1}  # slug -> nvidia.com/gpu per server
ALL_IMAGES = [IMG_DEFAULT, IMG_SCIPY, IMG_R, IMG_GPU]


def _h(*parts: object) -> float:
    """Deterministic pseudo-random number in [0, 1) from the given parts."""
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gauss(x: float, mu: float, sd: float) -> float:
    return math.exp(-((x - mu) ** 2) / (2 * sd * sd))


def load_curve(t: datetime) -> float:
    """0..1 share of the class that is online at time t (Berlin time, weekdays)."""
    local = t + timedelta(hours=1)
    h = local.hour + local.minute / 60
    day = 0.35 if local.weekday() >= 5 else 1.0
    base = max(_gauss(h, 10.5, 1.3), 0.85 * _gauss(h, 14.5, 1.6), 0.25 * _gauss(h, 20, 1.5))
    wobble = 0.04 * math.sin(t.timestamp() / 400) + 0.03 * (
        _h("w", int(t.timestamp() // 300)) - 0.5
    )
    return max(0.0, min(1.0, 0.1 + 0.9 * base * day + wobble))


class DemoCluster:
    def __init__(self) -> None:
        rnd = random.Random(42)
        self.users = [f"{n}.{rnd.choice(LAST)}" for n in FIRST]
        self.admins = {"ada.k", self.users[1]}
        self.users[0] = "ada.k"
        self.order = self.users[:]
        rnd.shuffle(self.order)
        self.profile = {
            u: rnd.choices(list(PROFILES), weights=[6, 3, 1, 1.5])[0] for u in self.users
        }
        self.group = {
            u: ("staff" if u in self.admins else rnd.choice(["cohort-2026-11", "cohort-2026-12"]))
            for u in self.users
        }
        self.started = datetime.now(UTC)
        self.deleted_users = ["kai.m", "lotte.b", "ruben.s"]  # still have volumes -> orphaned

    # --- raw objects ---------------------------------------------------------

    def _nodes(self, now: datetime) -> list[dict]:
        def node(
            name: str,
            purpose: str,
            cpu: int,
            mem_gi: int,
            itype: str,
            zone: str,
            age: timedelta,
            cordoned: bool = False,
            images: list[str] | None = None,
            gpus: int = 0,
            pool: str | None = None,
        ) -> dict:
            alloc = {
                "cpu": f"{cpu * 1000 - 300}m",
                "memory": f"{mem_gi * 1024 - 1700}Mi",
                "pods": "110",
            }
            if gpus:
                alloc["nvidia.com/gpu"] = str(gpus)
            return {
                "metadata": {
                    "name": name,
                    "creationTimestamp": _iso(now - age),
                    "labels": {
                        "hub.jupyter.org/node-purpose": purpose,
                        "cloud.google.com/gke-nodepool": pool or f"{purpose}-pool",
                        "node.kubernetes.io/instance-type": itype,
                        "topology.kubernetes.io/zone": zone,
                    },
                },
                "spec": {"unschedulable": cordoned},
                "status": {
                    "allocatable": alloc,
                    "conditions": [{"type": "Ready", "status": "True"}],
                    "nodeInfo": {"kubeletVersion": "v1.33.4-gke.1200"},
                    "images": [{"names": [i]} for i in (images or [])],
                },
            }

        all_imgs = ALL_IMAGES
        return [
            node(
                "gke-core-pool-7f3a",
                "core",
                4,
                16,
                "e2-standard-4",
                "europe-west3-a",
                timedelta(days=41),
            ),
            node(
                "gke-user-pool-2b91",
                "user",
                8,
                64,
                "n2-highmem-8",
                "europe-west3-a",
                timedelta(days=12),
                images=all_imgs,
            ),
            node(
                "gke-user-pool-5c07",
                "user",
                8,
                64,
                "n2-highmem-8",
                "europe-west3-b",
                timedelta(days=12),
                images=all_imgs,
            ),
            node(
                "gke-user-pool-9d44",
                "user",
                8,
                64,
                "n2-highmem-8",
                "europe-west3-b",
                timedelta(days=3),
                cordoned=True,
                images=all_imgs,
            ),
            node(
                "gke-user-pool-e1c8",
                "user",
                8,
                64,
                "n2-highmem-8",
                "europe-west3-a",
                timedelta(minutes=23),
                images=[IMG_DEFAULT, IMG_R],
            ),
            node(
                "gke-gpu-pool-4a11",
                "user",
                24,
                96,
                "g2-standard-24",
                "europe-west3-a",
                timedelta(days=9),
                images=all_imgs,
                gpus=2,
                pool="gpu-pool",
            ),
            node(
                "gke-gpu-pool-8c3e",
                "user",
                24,
                96,
                "g2-standard-24",
                "europe-west3-b",
                timedelta(days=9),
                images=all_imgs,
                gpus=2,
                pool="gpu-pool",
            ),
        ]

    @staticmethod
    def _pod(
        name: str,
        labels: dict,
        node: str | None,
        image: str,
        created: datetime,
        cpu: float = 0.1,
        mem: float = 0.25 * GI,
        cpu_lim: float | None = None,
        mem_lim: float | None = None,
        ready: bool = True,
        phase: str = "Running",
        restarts: int = 0,
        waiting: str | None = None,
        last: str | None = None,
        unschedulable: bool = False,
        annotations: dict | None = None,
        claim: str | None = None,
        init_images: list[str] | None = None,
        gpu: int = 0,
    ) -> dict:
        res: dict = {"requests": {"cpu": f"{int(cpu * 1000)}m", "memory": str(int(mem))}}
        if cpu_lim or mem_lim:
            res["limits"] = {
                "cpu": f"{int((cpu_lim or cpu) * 1000)}m",
                "memory": str(int(mem_lim or mem)),
            }
        if gpu:
            # Like most GPU profiles: only a limit, which implies an equal request.
            res.setdefault("limits", {})["nvidia.com/gpu"] = str(gpu)
        state: dict = (
            {"running": {}}
            if ready
            else (
                {"waiting": {"reason": waiting}}
                if waiting
                else {"waiting": {"reason": "ContainerCreating"}}
            )
        )
        cs = {"name": "notebook", "ready": ready, "restartCount": restarts, "state": state}
        if last:
            cs["lastState"] = {"terminated": {"reason": last}}
        status: dict = {"phase": phase, "containerStatuses": [] if unschedulable else [cs]}
        if unschedulable:
            status["conditions"] = [
                {"type": "PodScheduled", "status": "False", "reason": "Unschedulable"}
            ]
        spec: dict = {
            "nodeName": node,
            "containers": [{"name": "notebook", "image": image, "resources": res}],
        }
        if claim:
            spec["volumes"] = [{"name": "home", "persistentVolumeClaim": {"claimName": claim}}]
        if init_images:
            spec["initContainers"] = [
                {"name": f"image-pull-{i}", "image": img} for i, img in enumerate(init_images)
            ]
        return {
            "metadata": {
                "name": name,
                "namespace": NS,
                "labels": labels,
                "annotations": annotations or {},
                "creationTimestamp": _iso(created),
            },
            "spec": spec,
            "status": status,
        }

    def _workload(
        self,
        kind: str,
        name: str,
        component: str,
        desired: int,
        ready: int,
        images: list[str],
        init_images: list[str] | None = None,
    ) -> dict:
        labels = {
            "app": "jupyterhub",
            "component": component,
            "release": "jhub",
            "chart": "jupyterhub-4.4.5",
            "heritage": "Helm",
        }
        tpl: dict = {"containers": [{"name": component, "image": i} for i in images]}
        if init_images:
            tpl["initContainers"] = [
                {
                    "name": f"image-pull-singleuser{'' if i == 0 else f'-profilelist-{i}'}",
                    "image": img,
                }
                for i, img in enumerate(init_images)
            ]
        status = (
            {"desiredNumberScheduled": desired, "numberReady": ready}
            if kind == "DaemonSet"
            else {"readyReplicas": ready}
        )
        return {
            "metadata": {"name": name, "namespace": NS, "labels": labels},
            "spec": {"replicas": desired, "template": {"spec": tpl}},
            "status": status,
        }

    def raw(self, now: datetime, cull_timeout: int) -> tuple[ClusterRaw, list[dict], str]:
        nodes = self._nodes(now)
        user_nodes = [n["metadata"]["name"] for n in nodes[1:]]
        sched_nodes = [n for n in user_nodes if "9d44" not in n]
        core = nodes[0]["metadata"]["name"]
        pods: list[dict] = []
        usage: list[dict] = []
        hub_users: list[dict] = []
        events: list[dict] = []
        minute = int(now.timestamp() // 60)

        def lbl(component: str, **extra: str) -> dict:
            return {"app": "jupyterhub", "component": component, "release": "jhub", **extra}

        # --- core components
        boot = now - timedelta(days=6, hours=3)
        pods.append(
            self._pod(
                "hub-6d8f9c7b5-x2kqp",
                lbl("hub"),
                core,
                "quay.io/jupyterhub/k8s-hub:4.4.5",
                boot,
                0.2,
                0.5 * GI,
                claim="hub-db-dir",
            )
        )
        pods.append(
            self._pod(
                "proxy-7c9d4b8f6-mj4tn",
                lbl("proxy"),
                core,
                "quay.io/jupyterhub/configurable-http-proxy:5.1.0",
                boot,
                0.2,
                0.5 * GI,
            )
        )
        for sfx in ("q8w2d", "t5m7k"):
            pods.append(
                self._pod(
                    f"user-scheduler-5b6c8d9f4-{sfx}",
                    lbl("user-scheduler"),
                    core,
                    "registry.k8s.io/kube-scheduler:v1.33.4",
                    boot,
                    0.05,
                    0.25 * GI,
                )
            )
        for i, n in enumerate(user_nodes):
            fresh = n.endswith("e1c8")
            pods.append(
                self._pod(
                    f"continuous-image-puller-{'abcdefgh'[i]}{i}k9z",
                    lbl("continuous-image-puller"),
                    n,
                    "registry.k8s.io/pause:3.10",
                    now - (timedelta(minutes=20) if fresh else timedelta(days=3)),
                    0,
                    0,
                    ready=not fresh,
                    waiting=f"Init:0/{len(ALL_IMAGES)}" if fresh else None,
                    phase="Pending" if fresh else "Running",
                )
            )

        # --- user servers
        n_online = round(len(self.users) * 0.62 * load_curve(now))
        online = self.order[:n_online]
        volumes_mounted = set()
        gpu_nodes = [n for n in sched_nodes if "gpu-pool" in n]
        node_load: dict[str, float] = {n: 0.0 for n in sched_nodes if n not in gpu_nodes}
        gpu_free: dict[str, int] = {n: 2 for n in gpu_nodes}
        spawning = set(online[-2:]) if n_online > 6 else set()
        crash_user = online[3] if n_online > 10 else None

        for u in self.users:
            servers: dict = {}
            last_seen = now - timedelta(hours=3 + 70 * _h("seen", u), minutes=7)
            if u in online:
                session_start = now - timedelta(minutes=12 + int(150 * _h("start", u, now.date())))
                # Idle users drift towards the cull timeout; active users touched recently.
                idle_s = (
                    60 * 3 * _h("act", u, minute // 3)
                    if _h("busy", u, now.hour) < 0.68
                    else cull_timeout * (0.25 + 0.7 * _h("idle", u, now.hour))
                )
                last_act = now - timedelta(seconds=idle_s)
                last_seen = last_act
                slug = self.profile[u]
                gpu = GPU_PROFILES.get(slug, 0)
                free = [n for n in gpu_nodes if gpu_free[n] >= gpu] if gpu else []
                if gpu and not free:
                    slug, gpu = "standard", 0  # every GPU is taken: they settle for CPU
                image, c_req, m_req, c_lim, m_lim = PROFILES[slug]
                is_spawning = u in spawning
                if gpu:
                    node = max(free, key=lambda n: gpu_free[n] + 0.01 * _h(u, n))
                    gpu_free[node] -= gpu
                else:
                    node = min(node_load, key=lambda n: node_load[n] + 0.01 * _h(u, n))
                pending_unsched = is_spawning and u == online[-1] and slug == "datascience"
                if not pending_unsched and not gpu:
                    node_load[node] += c_req
                pod_name = f"jupyter-{u.replace('.', '-2e')}"
                claim = f"claim-{u.replace('.', '-2e')}"
                volumes_mounted.add(claim)
                crashing = u == crash_user
                pods.append(
                    self._pod(
                        pod_name,
                        lbl(
                            "singleuser-server",
                            **{"hub.jupyter.org/username": u.replace(".", "-2e")},
                        ),
                        None if pending_unsched else node,
                        image,
                        now - timedelta(seconds=40) if is_spawning else session_start,
                        c_req,
                        m_req,
                        c_lim,
                        m_lim,
                        ready=not is_spawning and not crashing,
                        phase="Pending" if is_spawning else "Running",
                        restarts=4 if crashing else 0,
                        waiting="CrashLoopBackOff" if crashing else None,
                        last="OOMKilled" if crashing else None,
                        unschedulable=pending_unsched,
                        annotations={
                            "hub.jupyter.org/username": u,
                            "hub.jupyter.org/servername": "",
                        },
                        claim=claim,
                        gpu=gpu,
                    )
                )
                if not is_spawning and not crashing:
                    busy = idle_s < 300
                    usage.append(
                        {
                            "metadata": {"name": pod_name},
                            "containers": [
                                {
                                    "usage": {
                                        "cpu": f"{int(1000 * c_lim * (0.15 + 0.7 * _h('cpu', u, minute)) if busy else 8 + 30 * _h('c', u, minute))}m",
                                        "memory": str(
                                            int(m_req * (0.4 + 0.9 * _h("mem", u, minute // 10)))
                                        ),
                                    }
                                }
                            ],
                        }
                    )
                servers[""] = {
                    "name": "",
                    "ready": not is_spawning,
                    "pending": "spawn" if is_spawning else None,
                    "started": _iso(session_start),
                    "last_activity": _iso(last_act),
                    "url": f"/user/{u}/",
                    "user_options": {"profile": slug},
                }
                if is_spawning:
                    events.append(
                        self._event(
                            now - timedelta(seconds=35),
                            "Normal",
                            "Scheduled" if not pending_unsched else "FailedScheduling",
                            f"Pod/{pod_name}",
                            f"Successfully assigned {NS}/{pod_name} to {node}"
                            if not pending_unsched
                            else "0/5 nodes are available: 1 node(s) were unschedulable, 1 node(s) didn't match Pod's node affinity, 3 Insufficient memory. preemption: 0/5 nodes are available: 3 No preemption victims found.",
                            warning=pending_unsched,
                        )
                    )
                if crashing:
                    events.append(
                        self._event(
                            now - timedelta(seconds=50),
                            "Warning",
                            "BackOff",
                            f"Pod/{pod_name}",
                            f"Back-off restarting failed container notebook in pod {pod_name}",
                            warning=True,
                            count=17,
                        )
                    )
                    events.append(
                        self._event(
                            now - timedelta(minutes=6),
                            "Warning",
                            "OOMKilling",
                            f"Node/{node}",
                            f"Memory cgroup out of memory: Killed process (python) in pod {pod_name}",
                            warning=True,
                            count=4,
                        )
                    )
            hub_users.append(
                {
                    "name": u,
                    "admin": u in self.admins,
                    "groups": [self.group[u]],
                    "last_activity": _iso(last_seen),
                    "servers": servers,
                }
            )

        # --- user placeholders: room for the next users; pending ones mean "no headroom"
        cpu_nodes = list(node_load)
        free = sum(8 - 0.3 - node_load[n] for n in cpu_nodes)
        placeholders_ready = max(0, min(4, int(free // 1.0)))
        for i in range(4):
            ready = i < placeholders_ready
            pods.append(
                self._pod(
                    f"user-placeholder-{i}",
                    lbl("user-placeholder"),
                    cpu_nodes[i % len(cpu_nodes)] if ready else None,
                    "registry.k8s.io/pause:3.10",
                    now - timedelta(hours=2),
                    1.0,
                    4 * GI,
                    ready=ready,
                    phase="Running" if ready else "Pending",
                    unschedulable=not ready,
                )
            )
        if placeholders_ready < 4:
            events.append(
                self._event(
                    now - timedelta(minutes=2),
                    "Normal",
                    "TriggeredScaleUp",
                    "Pod/user-placeholder-3",
                    "pod triggered scale-up: [{gke-user-pool 4->5 (max: 8)}]",
                )
            )

        # --- workloads
        deployments = [
            self._workload("Deployment", "hub", "hub", 1, 1, ["quay.io/jupyterhub/k8s-hub:4.4.5"]),
            self._workload(
                "Deployment",
                "proxy",
                "proxy",
                1,
                1,
                ["quay.io/jupyterhub/configurable-http-proxy:5.1.0"],
            ),
            self._workload(
                "Deployment",
                "user-scheduler",
                "user-scheduler",
                2,
                2,
                ["registry.k8s.io/kube-scheduler:v1.33.4"],
            ),
        ]
        daemonsets = [
            self._workload(
                "DaemonSet",
                "continuous-image-puller",
                "continuous-image-puller",
                len(user_nodes),
                len(user_nodes) - 1,
                ["registry.k8s.io/pause:3.10"],
                init_images=ALL_IMAGES,
            )
        ]
        statefulsets = [
            self._workload(
                "StatefulSet",
                "user-placeholder",
                "user-placeholder",
                4,
                placeholders_ready,
                ["registry.k8s.io/pause:3.10"],
            )
        ]

        # --- volumes
        pvcs = [
            {
                "metadata": {
                    "name": "hub-db-dir",
                    "labels": lbl("hub"),
                    "creationTimestamp": _iso(now - timedelta(days=210)),
                },
                "spec": {"storageClassName": "standard-rwo"},
                "status": {"phase": "Bound", "capacity": {"storage": "1Gi"}},
            }
        ]
        for u in self.users + self.deleted_users:
            pvcs.append(
                {
                    "metadata": {
                        "name": f"claim-{u.replace('.', '-2e')}",
                        "labels": lbl("singleuser-storage"),
                        "annotations": {"hub.jupyter.org/username": u},
                        "creationTimestamp": _iso(now - timedelta(days=5 + 90 * _h("pvc", u))),
                    },
                    "spec": {"storageClassName": "standard-rwo"},
                    "status": {
                        "phase": "Bound",
                        "capacity": {
                            "storage": "20Gi" if self.profile.get(u) == "datascience" else "10Gi"
                        },
                    },
                }
            )

        # --- node metrics
        node_metrics = []
        for n in nodes:
            name = n["metadata"]["name"]
            if name == core:
                c, m = 0.9 + 0.3 * _h("core", minute), 5.1 * GI
            else:
                share = node_load.get(name, 0)
                c, m = (
                    0.3 + share * 0.55 * (0.8 + 0.4 * _h("n", name, minute)),
                    (2 + share * 2.6) * GI,
                )
            node_metrics.append(
                {
                    "metadata": {"name": name},
                    "usage": {"cpu": f"{int(c * 1000)}m", "memory": str(int(m))},
                }
            )

        events += [
            self._event(
                now - timedelta(minutes=19),
                "Normal",
                "Pulling",
                "Pod/continuous-image-puller-e4k9z",
                f'Pulling image "{IMG_SCIPY}"',
            ),
            self._event(
                now - timedelta(minutes=23),
                "Normal",
                "RegisteredNode",
                "Node/gke-user-pool-e1c8",
                "Node gke-user-pool-e1c8 event: Registered Node gke-user-pool-e1c8 in Controller",
            ),
            self._event(
                now - timedelta(minutes=41),
                "Normal",
                "NodeNotSchedulable",
                "Node/gke-user-pool-9d44",
                "Node gke-user-pool-9d44 status is now: NodeNotSchedulable (cordoned for upgrade)",
            ),
            self._event(
                now - timedelta(minutes=58),
                "Warning",
                "FailedMount",
                "Pod/jupyter-sami-2ep",
                'MountVolume.SetUp failed for volume "pvc-3f1c": rpc error: code = DeadlineExceeded',
                warning=True,
            ),
        ]

        raw = ClusterRaw(
            pods=pods,
            node_pods=pods,
            nodes=nodes,
            pvcs=pvcs,
            events=events,
            deployments=deployments,
            daemonsets=daemonsets,
            statefulsets=statefulsets,
            pod_metrics=usage,
            node_metrics=node_metrics,
            version="v1.33.4-gke.1200",
        )
        return raw, hub_users, self._metrics(now, hub_users)

    @staticmethod
    def _event(
        t: datetime,
        type_: str,
        reason: str,
        obj: str,
        msg: str,
        warning: bool = False,
        count: int = 1,
    ) -> dict:
        kind, name = obj.split("/", 1)
        return {
            "type": "Warning" if warning else type_,
            "reason": reason,
            "message": msg,
            "lastTimestamp": _iso(t),
            "count": count,
            "involvedObject": {"kind": kind, "name": name},
            "metadata": {"name": f"{name}.{reason}"},
        }

    def _metrics(self, now: datetime, hub_users: list[dict]) -> str:
        hours = (now - self.started).total_seconds() / 3600 + 140
        bounds = [0.5, 1, 2.5, 5, 10, 15, 30, 60, 120, 180, 300, 600]
        shares = [0, 0.004, 0.02, 0.07, 0.31, 0.23, 0.22, 0.09, 0.04, 0.01, 0.004, 0.001]
        ok_total = int(hours * 9.5)
        lines = ["# TYPE jupyterhub_server_spawn_duration_seconds histogram"]
        cum = 0.0
        for b, s in zip(bounds, shares, strict=True):
            cum += s
            lines.append(
                f'jupyterhub_server_spawn_duration_seconds_bucket{{le="{b}",status="success"}} '
                f"{int(ok_total * cum)}"
            )
        lines.append(
            f'jupyterhub_server_spawn_duration_seconds_bucket{{le="+Inf",status="success"}} {ok_total}'
        )
        lines.append(
            f'jupyterhub_server_spawn_duration_seconds_count{{status="success"}} {ok_total}'
        )
        lines.append(
            f'jupyterhub_server_spawn_duration_seconds_sum{{status="success"}} {ok_total * 19.4}'
        )
        for status, n in (("failure", int(hours * 0.21)), ("throttled", 3)):
            lines.append(
                f'jupyterhub_server_spawn_duration_seconds_bucket{{le="+Inf",status="{status}"}} {n}'
            )
            lines.append(f'jupyterhub_server_spawn_duration_seconds_count{{status="{status}"}} {n}')
        running = sum(1 for u in hub_users if u["servers"])
        lines += [
            "# TYPE jupyterhub_total_users gauge",
            f"jupyterhub_total_users {len(hub_users)}",
            "# TYPE jupyterhub_running_servers gauge",
            f"jupyterhub_running_servers {running}",
            "# TYPE jupyterhub_active_users gauge",
            f'jupyterhub_active_users{{period="24h"}} {max(running, 41)}',
            'jupyterhub_active_users{period="7d"} 54',
            f'jupyterhub_active_users{{period="30d"}} {len(hub_users)}',
            "# TYPE jupyterhub_request_duration_seconds histogram",
        ]
        for code, n in (
            ("200", int(hours * 4200)),
            ("302", int(hours * 310)),
            ("404", int(hours * 22)),
            ("503", int(hours * 1.3)),
        ):
            lines.append(
                f'jupyterhub_request_duration_seconds_count{{code="{code}",handler="x",method="GET"}} {n}'
            )
        return "\n".join(lines) + "\n"

    # --- public API ------------------------------------------------------------

    def snapshot(self, now: datetime, settings: Settings) -> Snapshot:
        raw, hub_users, metrics = self.raw(now, settings.cull_timeout)
        snap = build_snapshot(
            raw=raw,
            namespace=NS,
            cull_timeout=settings.cull_timeout,
            hub_users=hub_users,
            hub_version="5.5.5",
            hub_metrics=parse_hub_metrics(metrics),
            sources={
                k: SourceStatus(ok=True)
                for k in ("kubernetes", "hub_api", "hub_metrics", "metrics_server")
            },
            event_window_minutes=settings.event_window_minutes,
            now=now,
        )
        snap.demo = True
        return snap

    def history(self, now: datetime, settings: Settings) -> list[HistoryPoint]:
        """Back-fill the history window so the charts are not empty on first load."""
        step = max(60, int(settings.poll_interval))
        n = int(settings.history_hours * 3600 // step)
        return [
            history_point(self.snapshot(now - timedelta(seconds=step * i), settings))
            for i in range(n, 0, -1)
        ]


def dump(directory: str) -> None:
    """Write a static snapshot + history, used for the GitHub Pages demo."""
    settings = Settings(demo=True, poll_interval=120)
    cluster = DemoCluster()
    now = datetime.now(UTC).replace(microsecond=0)
    # Pin the static demo to a busy weekday mid-morning so it shows a full cluster.
    now = now.replace(hour=10, minute=12, second=0) - timedelta(days=(now.weekday() - 2) % 7)
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    snap = cluster.snapshot(now, settings)
    (out / "snapshot.json").write_text(snap.model_dump_json())
    hist = cluster.history(now, settings) + [history_point(snap)]
    (out / "history.json").write_text(json.dumps([json.loads(p.model_dump_json()) for p in hist]))
    print(f"Wrote {out / 'snapshot.json'} and {out / 'history.json'} ({len(hist)} points)")

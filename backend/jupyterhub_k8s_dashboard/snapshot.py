"""Turn raw Kubernetes objects and hub data into a :class:`Snapshot`.

This is where the Zero to JupyterHub knowledge lives: the ``component`` labels the chart
puts on its workloads, the ``hub.jupyter.org/*`` annotations KubeSpawner puts on user
pods and volumes, the ``hub.jupyter.org/node-purpose`` node label, and the init
containers of the image-puller DaemonSet.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from kubernetes.utils import parse_quantity

from .k8s import ClusterRaw
from .models import (
    ComponentInfo,
    Deployment,
    EventInfo,
    HistoryPoint,
    HubMetrics,
    ImagePullStatus,
    NodeInfo,
    PodInfo,
    Resources,
    ServerInfo,
    Snapshot,
    SourceStatus,
    Status,
    VolumeInfo,
)

log = logging.getLogger(__name__)

SINGLEUSER = "singleuser-server"
PLACEHOLDER = "user-placeholder"
USERNAME_KEY = "hub.jupyter.org/username"
SERVERNAME_KEY = "hub.jupyter.org/servername"
NODE_PURPOSE = "hub.jupyter.org/node-purpose"

# Display order for the chart's own components; anything else follows alphabetically.
COMPONENT_ORDER = [
    "hub",
    "proxy",
    "autohttps",
    "user-scheduler",
    "continuous-image-puller",
    "hook-image-puller",
    "user-placeholder",
]

# Node-pool labels used by the common managed Kubernetes offerings.
POOL_LABELS = [
    "cloud.google.com/gke-nodepool",
    "eks.amazonaws.com/nodegroup",
    "karpenter.sh/nodepool",
    "agentpool",
    "kubernetes.azure.com/agentpool",
    "doks.digitalocean.com/node-pool",
    "k8s.scaleway.com/pool-name",
    "node.kubernetes.io/pool",
    "node-pool",
]


# --- small helpers -----------------------------------------------------------


def _meta(obj: dict) -> dict:
    return obj.get("metadata") or {}


def _labels(obj: dict) -> dict:
    return _meta(obj).get("labels") or {}


def _annotations(obj: dict) -> dict:
    return _meta(obj).get("annotations") or {}


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    s = str(value).replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


_bad_quantities: set[str] = set()


def quantity(q: Any) -> float | None:
    """A Kubernetes quantity as a float; None (logged once) if it can't be parsed."""
    if q in (None, ""):
        return None
    return _parse(str(q))


@lru_cache(maxsize=4096)
def _parse(q: str) -> float | None:
    # A cluster has few distinct quantities ("250m", "1Gi", ...) repeated thousands of times.
    try:
        return float(parse_quantity(q))
    except (ValueError, TypeError, ArithmeticError):
        if q not in _bad_quantities:
            _bad_quantities.add(q)
            log.warning("Ignoring unparseable quantity %r", q)
        return None


cpu = mem = quantity

# Extended resources that are GPUs (or slices of one).
GPU_RESOURCES = frozenset(
    {"nvidia.com/gpu", "amd.com/gpu", "gpu.intel.com/i915", "gpu.intel.com/xe"}
)
GPU_PREFIXES = ("nvidia.com/mig-",)


def is_gpu(resource: str) -> bool:
    return resource in GPU_RESOURCES or resource.startswith(GPU_PREFIXES)


def gpus(resources: dict | None) -> float | None:
    """Total GPU devices in a requests/limits/allocatable dict; None if it names none."""
    vals = [quantity(v) for k, v in (resources or {}).items() if is_gpu(k)]
    return _sum(vals) if vals else None


def container_gpus(c: dict) -> float | None:
    # For extended resources a limit alone implies an equal request.
    res = c.get("resources") or {}
    req = gpus(res.get("requests"))
    return req if req is not None else gpus(res.get("limits"))


def _sum(values: Iterable[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) if vals else None


def normalize_image(ref: str) -> str:
    """docker.io/library/python:3.12 -> python:3.12, so node image lists compare cleanly."""
    for prefix in ("docker.io/library/", "docker.io/", "index.docker.io/library/"):
        if ref.startswith(prefix):
            return ref[len(prefix) :]
    return ref


def _is_terminated(pod: dict) -> bool:
    return (pod.get("status") or {}).get("phase") in ("Succeeded", "Failed")


# --- pods --------------------------------------------------------------------


def _pod_reason(pod: dict) -> str | None:
    status = pod.get("status") or {}
    for cs in status.get("containerStatuses") or []:
        state = cs.get("state") or {}
        if "waiting" in state and state["waiting"].get("reason"):
            return state["waiting"]["reason"]
        if "terminated" in state and state["terminated"].get("reason"):
            return state["terminated"]["reason"]
    for cs in status.get("initContainerStatuses") or []:
        waiting = (cs.get("state") or {}).get("waiting") or {}
        if waiting.get("reason") and waiting["reason"] != "PodInitializing":
            return f"Init:{waiting['reason']}"
    for cond in status.get("conditions") or []:
        if cond.get("type") == "PodScheduled" and cond.get("status") == "False":
            return cond.get("reason") or "Unschedulable"
    for cs in status.get("containerStatuses") or []:
        last = (cs.get("lastState") or {}).get("terminated") or {}
        if last.get("reason") and cs.get("restartCount", 0):
            return f"Last: {last['reason']}"
    return status.get("reason")


def pod_resources(pod: dict) -> tuple[Resources, Resources]:
    containers = (pod.get("spec") or {}).get("containers") or []
    req = Resources(
        cpu=_sum(
            cpu(((c.get("resources") or {}).get("requests") or {}).get("cpu")) for c in containers
        ),
        memory=_sum(
            mem(((c.get("resources") or {}).get("requests") or {}).get("memory"))
            for c in containers
        ),
        gpu=_sum(container_gpus(c) for c in containers),
    )
    lim = Resources(
        cpu=_sum(
            cpu(((c.get("resources") or {}).get("limits") or {}).get("cpu")) for c in containers
        ),
        memory=_sum(
            mem(((c.get("resources") or {}).get("limits") or {}).get("memory")) for c in containers
        ),
        gpu=_sum(gpus((c.get("resources") or {}).get("limits")) for c in containers),
    )
    return req, lim


def _requests(c: dict) -> tuple[float, float, float]:
    r = (c.get("resources") or {}).get("requests") or {}
    return cpu(r.get("cpu")) or 0.0, mem(r.get("memory")) or 0.0, container_gpus(c) or 0.0


def pod_effective_requests(pod: dict) -> Resources:
    """What the scheduler reserves on the node for this pod.

    max(sum(app containers) + sum(sidecars), the peak during init) + pod overhead, where
    sidecars are init containers with ``restartPolicy: Always`` and the peak during init
    is each regular init container plus the sidecars started before it.
    """
    spec = pod.get("spec") or {}
    apps = [_requests(c) for c in spec.get("containers") or []]
    inits = [(_requests(c), c.get("restartPolicy")) for c in spec.get("initContainers") or []]
    totals = []
    for i in (0, 1, 2):
        app = sum(r[i] for r in apps)
        sidecars = 0.0
        init_peak = 0.0
        for req, policy in inits:
            r = req[i]
            if policy == "Always":
                sidecars += r
                init_peak = max(init_peak, sidecars)
            else:
                init_peak = max(init_peak, sidecars + r)
        overhead = spec.get("overhead") or {}
        # Pod overhead covers CPU and memory only (index 2 is GPUs).
        extra = (quantity(overhead.get(("cpu", "memory")[i])) or 0.0) if i < 2 else 0.0
        totals.append(max(app + sidecars, init_peak) + extra)
    return Resources(cpu=totals[0], memory=totals[1], gpu=totals[2])


def pod_info(pod: dict, usage: dict[str, Resources]) -> PodInfo:
    status = pod.get("status") or {}
    statuses = status.get("containerStatuses") or []
    containers = (pod.get("spec") or {}).get("containers") or []
    req, lim = pod_resources(pod)
    name = _meta(pod).get("name", "?")
    ready = bool(statuses) and all(cs.get("ready") for cs in statuses)
    return PodInfo(
        name=name,
        phase=status.get("phase", "Unknown"),
        ready=ready,
        restarts=sum(cs.get("restartCount", 0) for cs in statuses),
        node=(pod.get("spec") or {}).get("nodeName"),
        created=_ts(_meta(pod).get("creationTimestamp")),
        image=containers[0].get("image") if containers else None,
        reason=None if ready else _pod_reason(pod),
        requests=req,
        limits=lim,
        usage=usage.get(name),
    )


def _metrics_usage(items: list[dict]) -> dict[str, Resources]:
    out: dict[str, Resources] = {}
    for item in items:
        name = _meta(item).get("name")
        if "containers" in item:
            containers = item.get("containers") or []
            out[name] = Resources(
                cpu=_sum(cpu((c.get("usage") or {}).get("cpu")) for c in containers),
                memory=_sum(mem((c.get("usage") or {}).get("memory")) for c in containers),
            )
        else:
            u = item.get("usage") or {}
            out[name] = Resources(cpu=cpu(u.get("cpu")), memory=mem(u.get("memory")))
    return out


# --- components ----------------------------------------------------------------


def _component_status(component: str, desired: int, ready: int, pods: list[PodInfo]) -> Status:
    if desired == 0:
        return "ok"
    if component == PLACEHOLDER:
        # Pending placeholders mean the cluster has no spare room for new users right now.
        return "ok" if ready == desired else "warning"
    if ready == 0:
        return "critical"
    if ready < desired:
        return "warning"
    if any(p.reason and "CrashLoop" in p.reason for p in pods):
        return "warning"
    return "ok"


def build_components(raw: ClusterRaw, usage: dict[str, Resources]) -> list[ComponentInfo]:
    pods_by_component: dict[str, list[PodInfo]] = defaultdict(list)
    for p in raw.pods:
        comp = _labels(p).get("component")
        if comp and comp != SINGLEUSER and not _is_terminated(p):
            pods_by_component[comp].append(pod_info(p, usage))

    seen: set[str] = set()
    out: list[ComponentInfo] = []

    def add(kind: str, obj: dict, desired: int, ready: int, images: list[str]) -> None:
        comp = _labels(obj)["component"]
        if comp in seen:
            return
        seen.add(comp)
        pods = sorted(pods_by_component.get(comp, []), key=lambda p: p.name)
        out.append(
            ComponentInfo(
                component=comp,
                kind=kind,
                name=_meta(obj).get("name", comp),
                desired=desired,
                ready=ready,
                restarts=sum(p.restarts for p in pods),
                images=images,
                status=_component_status(comp, desired, ready, pods),
                pods=pods,
            )
        )

    def images_of(obj: dict) -> list[str]:
        spec = ((obj.get("spec") or {}).get("template") or {}).get("spec") or {}
        return sorted({c.get("image") for c in spec.get("containers") or [] if c.get("image")})

    for d in raw.deployments:
        if "component" in _labels(d):
            st = d.get("status") or {}
            add(
                "Deployment",
                d,
                (d.get("spec") or {}).get("replicas", 1) or 0,
                st.get("readyReplicas", 0) or 0,
                images_of(d),
            )
    for s in raw.statefulsets:
        if "component" in _labels(s):
            st = s.get("status") or {}
            add(
                "StatefulSet",
                s,
                (s.get("spec") or {}).get("replicas", 1) or 0,
                st.get("readyReplicas", 0) or 0,
                images_of(s),
            )
    for ds in raw.daemonsets:
        if "component" in _labels(ds):
            st = ds.get("status") or {}
            add(
                "DaemonSet",
                ds,
                st.get("desiredNumberScheduled", 0) or 0,
                st.get("numberReady", 0) or 0,
                images_of(ds),
            )

    # Pods with a component label but no workload we could read (e.g. hook jobs).
    for comp, pods in pods_by_component.items():
        if comp in seen:
            continue
        out.append(
            ComponentInfo(
                component=comp,
                kind="Pods",
                name=comp,
                desired=len(pods),
                ready=sum(p.ready for p in pods),
                restarts=sum(p.restarts for p in pods),
                images=sorted({p.image for p in pods if p.image}),
                status=_component_status(comp, len(pods), sum(p.ready for p in pods), pods),
                pods=pods,
            )
        )

    def order(c: ComponentInfo) -> tuple[int, str]:
        idx = COMPONENT_ORDER.index(c.component) if c.component in COMPONENT_ORDER else 99
        return idx, c.component

    return sorted(out, key=order)


# --- nodes & image puller --------------------------------------------------------


def build_nodes(raw: ClusterRaw) -> list[NodeInfo]:
    node_usage = _metrics_usage(raw.node_metrics)
    requested: dict[str, list[Resources]] = defaultdict(list)
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for p in raw.node_pods:
        node = (p.get("spec") or {}).get("nodeName")
        if not node or _is_terminated(p):
            continue
        requested[node].append(pod_effective_requests(p))
        counts[node]["total"] += 1
        comp = _labels(p).get("component")
        if comp == SINGLEUSER:
            counts[node]["user"] += 1
        elif comp == PLACEHOLDER:
            counts[node]["placeholder"] += 1

    out: list[NodeInfo] = []
    for n in raw.nodes:
        labels = _labels(n)
        name = _meta(n).get("name", "?")
        status = n.get("status") or {}
        alloc = status.get("allocatable") or {}
        conditions = {c.get("type"): c.get("status") for c in status.get("conditions") or []}
        purpose = labels.get(NODE_PURPOSE)
        images: list[str] = []
        for img in status.get("images") or []:
            images.extend(normalize_image(x) for x in img.get("names") or [] if "@sha256" not in x)
        out.append(
            NodeInfo(
                name=name,
                pool=next((labels[k] for k in POOL_LABELS if labels.get(k)), None),
                purpose=purpose if purpose in ("core", "user") else "any",
                instance_type=labels.get("node.kubernetes.io/instance-type")
                or labels.get("beta.kubernetes.io/instance-type"),
                zone=labels.get("topology.kubernetes.io/zone"),
                ready=conditions.get("Ready") == "True",
                schedulable=not (n.get("spec") or {}).get("unschedulable", False),
                kubelet_version=(status.get("nodeInfo") or {}).get("kubeletVersion"),
                created=_ts(_meta(n).get("creationTimestamp")),
                allocatable=Resources(
                    cpu=cpu(alloc.get("cpu")), memory=mem(alloc.get("memory")), gpu=gpus(alloc)
                ),
                requested=Resources(
                    cpu=_sum(r.cpu for r in requested[name]) or 0.0,
                    memory=_sum(r.memory for r in requested[name]) or 0.0,
                    gpu=_sum(r.gpu for r in requested[name]) or 0.0,
                ),
                usage=node_usage.get(name),
                pods_allocatable=int(alloc.get("pods", 0) or 0),
                pods_total=counts[name]["total"],
                user_pods=counts[name]["user"],
                placeholder_pods=counts[name]["placeholder"],
                images=sorted(set(images)),
            )
        )
    return sorted(out, key=lambda n: ({"core": 0, "user": 1, "any": 2}[n.purpose], n.name))


def user_nodes(nodes: list[NodeInfo]) -> list[NodeInfo]:
    """Nodes that can run user servers: those labelled user, or all if nobody labels them."""
    labelled = [n for n in nodes if n.purpose == "user"]
    return labelled or [n for n in nodes if n.purpose != "core"] or nodes


def build_image_pull(raw: ClusterRaw, nodes: list[NodeInfo]) -> ImagePullStatus | None:
    puller = next(
        (d for d in raw.daemonsets if _labels(d).get("component") == "continuous-image-puller"),
        None,
    )
    images: set[str] = set()
    desired = ready = 0
    if puller:
        spec = ((puller.get("spec") or {}).get("template") or {}).get("spec") or {}
        for c in spec.get("initContainers") or []:
            if c.get("image") and not c.get("name", "").startswith("image-pull-metadata"):
                images.add(normalize_image(c["image"]))
        st = puller.get("status") or {}
        desired, ready = st.get("desiredNumberScheduled", 0) or 0, st.get("numberReady", 0) or 0
    # Without a puller, fall back to whatever user servers are actually running. With one,
    # only its list counts: other images (a custom image someone typed in) are not
    # expected to be pre-pulled.
    for p in raw.pods if not puller else []:
        if _labels(p).get("component") == SINGLEUSER:
            for c in (p.get("spec") or {}).get("containers") or []:
                if c.get("image"):
                    images.add(normalize_image(c["image"]))
    if not images:
        return None
    targets = user_nodes(nodes)
    ordered = sorted(images)
    return ImagePullStatus(
        images=ordered,
        nodes=[n.name for n in targets],
        present={n.name: [i for i in ordered if i in set(n.images)] for n in targets},
        puller_desired=desired,
        puller_ready=ready,
    )


# --- users, servers, volumes ------------------------------------------------------


def build_volumes(raw: ClusterRaw, hub_users: set[str] | None) -> list[VolumeInfo]:
    mounted: set[str] = set()
    for p in raw.pods:
        if _is_terminated(p):
            continue
        for v in (p.get("spec") or {}).get("volumes") or []:
            claim = (v.get("persistentVolumeClaim") or {}).get("claimName")
            if claim:
                mounted.add(claim)
    out = []
    for pvc in raw.pvcs:
        name = _meta(pvc).get("name", "?")
        user = _annotations(pvc).get(USERNAME_KEY)
        is_user_volume = user is not None or _labels(pvc).get("component") == "singleuser-storage"
        status = pvc.get("status") or {}
        out.append(
            VolumeInfo(
                name=name,
                user=user,
                phase=status.get("phase", "Unknown"),
                capacity=mem(
                    (status.get("capacity") or {}).get("storage")
                    or (((pvc.get("spec") or {}).get("resources") or {}).get("requests") or {}).get(
                        "storage"
                    )
                ),
                storage_class=(pvc.get("spec") or {}).get("storageClassName"),
                created=_ts(_meta(pvc).get("creationTimestamp")),
                orphaned=bool(
                    is_user_volume and hub_users is not None and user and user not in hub_users
                ),
                in_use=name in mounted,
            )
        )
    return sorted(out, key=lambda v: (v.user is None, v.user or v.name))


def _pod_claims(pod: dict) -> list[str]:
    return [
        claim
        for v in (pod.get("spec") or {}).get("volumes") or []
        if (claim := (v.get("persistentVolumeClaim") or {}).get("claimName"))
    ]


def build_servers(
    raw: ClusterRaw,
    hub_users: list[dict] | None,
    usage: dict[str, Resources],
    volumes: list[VolumeInfo],
    hub_user_names: set[str] | None = None,
) -> list[ServerInfo]:
    """User servers as the hub sees them, plus user pods the hub does not know about.

    ``hub_users`` may be only the users with active servers; ``hub_user_names`` is the
    full set of names (used to resolve escaped username labels on old pods).
    """
    known = hub_user_names or {u["name"] for u in hub_users or []}
    pods: dict[tuple[str, str], dict] = {}
    for p in raw.pods:
        if _labels(p).get("component") != SINGLEUSER or _is_terminated(p):
            continue
        ann = _annotations(p)
        user = ann.get(USERNAME_KEY)
        if not user:
            # Labels hold an escaped name; trust one only if it is a real hub user.
            label = _labels(p).get(USERNAME_KEY)
            user = label if label in known else None
        user = user or _meta(p).get("name", "?")
        pods[(user, ann.get(SERVERNAME_KEY, ""))] = p
    user_volumes = {v.name for v in volumes if v.user}
    default_volume = {v.user: v.name for v in volumes if v.user}

    def volume_for(user: str, sname: str, pod: dict | None) -> str | None:
        if pod is not None:
            claims = [c for c in _pod_claims(pod) if c in user_volumes]
            if claims:
                return claims[0]
        return default_volume.get(user) if not sname else None

    out: list[ServerInfo] = []
    if hub_users is None:
        # Hub unreachable: fall back to what Kubernetes shows.
        for (user, sname), p in pods.items():
            info = pod_info(p, usage)
            out.append(
                ServerInfo(
                    user=user,
                    server_name=sname,
                    state="running" if info.ready else "spawning",
                    started=info.created,
                    pod=info,
                    volume=volume_for(user, sname, p),
                )
            )
        return sorted(out, key=lambda s: (s.user, s.server_name))

    matched: set[tuple[str, str]] = set()
    for u in hub_users:
        for sname, s in (u.get("servers") or {}).items():
            pending = s.get("pending")
            if pending == "stop":
                state = "stopping"
            elif pending == "spawn" or not s.get("ready"):
                state = "spawning"
            else:
                state = "running"
            key = (u["name"], sname or "")
            matched.add(key)
            pod = pods.get(key)
            options = s.get("user_options") or {}
            out.append(
                ServerInfo(
                    user=u["name"],
                    server_name=sname or "",
                    admin=bool(u.get("admin")),
                    groups=list(u.get("groups") or []),
                    state=state,
                    started=_ts(s.get("started")),
                    last_activity=_ts(s.get("last_activity")) or _ts(u.get("last_activity")),
                    profile=options.get("profile") or options.get("profile_slug"),
                    pod=pod_info(pod, usage) if pod else None,
                    volume=volume_for(u["name"], sname or "", pod),
                )
            )
    # Pods the hub has no server for: left behind by a failed stop or a hub that lost
    # its state. They still hold node capacity.
    for key, p in pods.items():
        if key in matched:
            continue
        info = pod_info(p, usage)
        out.append(
            ServerInfo(
                user=key[0],
                server_name=key[1],
                state="orphaned",
                started=info.created,
                pod=info,
                volume=volume_for(key[0], key[1], p),
            )
        )
    return sorted(out, key=lambda s: (s.user, s.server_name))


# --- events -------------------------------------------------------------------


def build_events(raw: ClusterRaw, now: datetime, window_minutes: int) -> list[EventInfo]:
    cutoff = now - timedelta(minutes=window_minutes)
    out = []
    for e in raw.events:
        t = (
            _ts(e.get("lastTimestamp"))
            or _ts(e.get("eventTime"))
            or _ts(_meta(e).get("creationTimestamp"))
        )
        if t and t < cutoff:
            continue
        obj = e.get("involvedObject") or {}
        out.append(
            EventInfo(
                time=t,
                type=e.get("type", "Normal"),
                reason=e.get("reason", ""),
                object=f"{obj.get('kind', '')}/{obj.get('name', '')}",
                message=(e.get("message") or "").strip(),
                count=e.get("count") or 1,
            )
        )
    out.sort(key=lambda e: e.time or now, reverse=True)
    return out[:200]


# --- top level -----------------------------------------------------------------


def _chart_info(raw: ClusterRaw) -> tuple[str | None, str | None]:
    hub = next((d for d in raw.deployments if _labels(d).get("component") == "hub"), None)
    if not hub:
        return None, None
    labels = _labels(hub)
    release = labels.get("release") or labels.get("app.kubernetes.io/instance")
    chart = labels.get("chart") or labels.get("helm.sh/chart") or ""
    version = chart.removeprefix("jupyterhub-") if chart.startswith("jupyterhub-") else None
    return release, version


def build_snapshot(
    *,
    raw: ClusterRaw,
    namespace: str,
    cull_timeout: int,
    hub_users: list[dict] | None,
    hub_version: str | None,
    hub_metrics: HubMetrics | None,
    sources: dict[str, SourceStatus],
    event_window_minutes: int = 120,
    now: datetime | None = None,
    hub_user_names: set[str] | None = None,
) -> Snapshot:
    """Join everything into one snapshot.

    ``hub_users`` are user models with their servers (all users, or only those with
    active servers); ``hub_user_names`` is every user the hub has, if known separately.
    """
    now = now or datetime.now(UTC)
    usage = _metrics_usage(raw.pod_metrics)
    nodes = build_nodes(raw)
    names = None
    if hub_users is not None:
        names = (hub_user_names or set()) | {u["name"] for u in hub_users}
    volumes = build_volumes(raw, names)
    sources = dict(sources)
    if (
        hub_users
        and not any("servers" in u for u in hub_users)
        and any(_labels(p).get("component") == SINGLEUSER for p in raw.pods)
    ):
        sources["hub_api"] = SourceStatus(
            ok=False,
            error="The hub returned users without servers: the service token needs read:servers",
        )
    release, chart_version = _chart_info(raw)
    return Snapshot(
        generated_at=now,
        deployment=Deployment(
            namespace=namespace,
            release=release,
            chart_version=chart_version,
            hub_version=hub_version,
            kubernetes_version=raw.version,
            cull_timeout=cull_timeout,
        ),
        sources=sources,
        total_users=len(names) if names is not None else None,
        servers=build_servers(raw, hub_users, usage, volumes, names),
        components=build_components(raw, usage),
        nodes=nodes,
        image_pull=build_image_pull(raw, nodes),
        volumes=volumes,
        hub_metrics=hub_metrics,
        events=build_events(raw, now, event_window_minutes),
    )


def history_point(s: Snapshot) -> HistoryPoint:
    nodes = user_nodes(s.nodes)
    five_min_ago = s.generated_at - timedelta(minutes=5)
    used_cpu = [n.usage.cpu for n in nodes if n.usage and n.usage.cpu is not None]
    used_mem = [n.usage.memory for n in nodes if n.usage and n.usage.memory is not None]
    return HistoryPoint(
        t=s.generated_at,
        running=sum(1 for x in s.servers if x.state == "running"),
        spawning=sum(1 for x in s.servers if x.state == "spawning"),
        active=sum(
            1
            for x in s.servers
            if x.state == "running" and x.last_activity and x.last_activity >= five_min_ago
        ),
        cpu_used=sum(used_cpu) if used_cpu else None,
        cpu_requested=sum(n.requested.cpu or 0 for n in nodes),
        cpu_allocatable=sum(n.allocatable.cpu or 0 for n in nodes),
        mem_used=sum(used_mem) if used_mem else None,
        mem_requested=sum(n.requested.memory or 0 for n in nodes),
        mem_allocatable=sum(n.allocatable.memory or 0 for n in nodes),
        gpu_requested=sum(n.requested.gpu or 0 for n in nodes),
        gpu_allocatable=sum(n.allocatable.gpu or 0 for n in nodes),
    )

"""Read-only access to the Kubernetes API.

Everything is converted to plain JSON-shaped dicts (camelCase, as kubectl shows it) so
the snapshot assembly in :mod:`snapshot` is pure and can be tested with fixtures.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

log = logging.getLogger(__name__)

# Pods that no longer hold resources on their node.
ACTIVE_PODS = "status.phase!=Succeeded,status.phase!=Failed"
PAGE_SIZE = 500


def load_kube_config() -> None:
    try:
        config.load_incluster_config()
        log.info("Using in-cluster Kubernetes config")
    except config.ConfigException:
        config.load_kube_config()
        log.info("Using local kubeconfig")


@dataclass
class ClusterRaw:
    pods: list[dict] = field(default_factory=list)  # pods in the hub namespace
    node_pods: list[dict] = field(default_factory=list)  # pods in all namespaces (for requests)
    nodes: list[dict] = field(default_factory=list)
    pvcs: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    deployments: list[dict] = field(default_factory=list)
    daemonsets: list[dict] = field(default_factory=list)
    statefulsets: list[dict] = field(default_factory=list)
    pod_metrics: list[dict] = field(default_factory=list)
    node_metrics: list[dict] = field(default_factory=list)
    version: str | None = None
    errors: dict[str, str] = field(default_factory=dict)  # source -> message


def _err(e: Exception) -> str:
    if isinstance(e, ApiException):
        return f"{e.status} {e.reason}"
    return f"{type(e).__name__}: {e}"


def _requests_only(c: dict) -> dict:
    out = {"resources": {"requests": (c.get("resources") or {}).get("requests") or {}}}
    if c.get("restartPolicy"):
        out["restartPolicy"] = c["restartPolicy"]
    return out


def slim_pod(pod: dict) -> dict:
    """Keep only what node accounting needs from a pod in another namespace.

    Pods elsewhere in the cluster can carry environment variables and commands that are
    none of the dashboard's business; drop everything but placement, phase, the
    ``component`` label and resource requests.
    """
    meta = pod.get("metadata") or {}
    spec = pod.get("spec") or {}
    labels = meta.get("labels") or {}
    out_spec: dict[str, Any] = {
        "nodeName": spec.get("nodeName"),
        "containers": [_requests_only(c) for c in spec.get("containers") or []],
        "initContainers": [_requests_only(c) for c in spec.get("initContainers") or []],
    }
    if spec.get("overhead"):
        out_spec["overhead"] = spec["overhead"]
    return {
        "metadata": {
            "name": meta.get("name"),
            "namespace": meta.get("namespace"),
            "labels": {"component": labels["component"]} if "component" in labels else {},
        },
        "spec": out_spec,
        "status": {"phase": (pod.get("status") or {}).get("phase")},
    }


class ClusterReader:
    """Holds one API client for the life of the process (connection reuse)."""

    def __init__(self, namespace: str, *, all_namespace_pods: bool = True, timeout: float = 30):
        self.namespace = namespace
        self.all_namespace_pods = all_namespace_pods
        self.timeout = (5, timeout)  # (connect, read) seconds
        self.api = client.ApiClient()
        self.core = client.CoreV1Api(self.api)
        self.apps = client.AppsV1Api(self.api)
        self.custom = client.CustomObjectsApi(self.api)
        self.versions = client.VersionApi(self.api)

    def close(self) -> None:
        self.api.close()

    def _list(self, fn: Callable[..., Any], *args: Any, **kw: Any) -> list[dict]:
        """Follow `continue` tokens so large lists arrive in pages."""
        items: list[dict] = []
        token = None
        while True:
            r = fn(*args, limit=PAGE_SIZE, _continue=token, _request_timeout=self.timeout, **kw)
            items.extend(self.api.sanitize_for_serialization(r.items))
            token = r.metadata._continue if r.metadata else None
            if not token:
                return items

    def fetch(self) -> ClusterRaw:
        """Blocking; run it in a thread."""
        ns = self.namespace
        raw = ClusterRaw()

        def grab(source: str, fn: Callable[[], Any]) -> Any:
            try:
                return fn()
            except Exception as e:  # noqa: BLE001 - every source is optional
                log.warning("Could not read %s: %s", source, _err(e))
                raw.errors[source] = _err(e)
                return None

        if (r := grab("pods", lambda: self._list(self.core.list_namespaced_pod, ns))) is not None:
            raw.pods = r
        if (r := grab("nodes", lambda: self._list(self.core.list_node))) is not None:
            raw.nodes = r
        node_pods = None
        if self.all_namespace_pods:
            node_pods = grab(
                "pods (all namespaces)",
                lambda: self._list(
                    self.core.list_pod_for_all_namespaces, field_selector=ACTIVE_PODS
                ),
            )
        raw.node_pods = [slim_pod(p) for p in (node_pods if node_pods is not None else raw.pods)]

        for source, fn in (
            ("persistentvolumeclaims", self.core.list_namespaced_persistent_volume_claim),
            ("events", self.core.list_namespaced_event),
            ("deployments", self.apps.list_namespaced_deployment),
            ("daemonsets", self.apps.list_namespaced_daemon_set),
            ("statefulsets", self.apps.list_namespaced_stateful_set),
        ):
            if (r := grab(source, lambda fn=fn: self._list(fn, ns))) is not None:
                setattr(raw, source if source != "persistentvolumeclaims" else "pvcs", r)

        m = grab(
            "metrics-server",
            lambda: self.custom.list_namespaced_custom_object(
                "metrics.k8s.io", "v1beta1", ns, "pods", _request_timeout=self.timeout
            ),
        )
        if m is not None:
            raw.pod_metrics = m.get("items", [])
            nm = grab(
                "metrics-server",
                lambda: self.custom.list_cluster_custom_object(
                    "metrics.k8s.io", "v1beta1", "nodes", _request_timeout=self.timeout
                ),
            )
            if nm is not None:
                raw.node_metrics = nm.get("items", [])

        v = grab("version", lambda: self.versions.get_code(_request_timeout=self.timeout))
        if v is not None:
            raw.version = v.git_version
        return raw

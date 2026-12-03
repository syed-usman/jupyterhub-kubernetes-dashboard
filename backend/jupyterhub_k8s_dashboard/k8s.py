"""Read-only access to the Kubernetes API.

Everything is converted to plain JSON-shaped dicts (camelCase, as kubectl shows it) so
the snapshot assembly in :mod:`snapshot` is pure and can be tested with fixtures.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

log = logging.getLogger(__name__)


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


def fetch_cluster(namespace: str) -> ClusterRaw:
    """Blocking; run it in a thread."""
    api = client.ApiClient()
    core = client.CoreV1Api(api)
    apps = client.AppsV1Api(api)
    custom = client.CustomObjectsApi(api)
    plain = api.sanitize_for_serialization
    raw = ClusterRaw()

    def grab(source: str, fn: Any, *args: Any) -> Any:
        try:
            return fn(*args)
        except Exception as e:  # noqa: BLE001 - every source is optional but one
            log.warning("Could not read %s: %s", source, _err(e))
            raw.errors[source] = _err(e)
            return None

    if (r := grab("pods", core.list_namespaced_pod, namespace)) is not None:
        raw.pods = plain(r.items)
    if (r := grab("nodes", core.list_node)) is not None:
        raw.nodes = plain(r.items)
    if (r := grab("pods (all namespaces)", core.list_pod_for_all_namespaces)) is not None:
        raw.node_pods = plain(r.items)
    else:
        raw.node_pods = raw.pods
    if (
        r := grab("persistentvolumeclaims", core.list_namespaced_persistent_volume_claim, namespace)
    ) is not None:
        raw.pvcs = plain(r.items)
    if (r := grab("events", core.list_namespaced_event, namespace)) is not None:
        raw.events = plain(r.items)
    if (r := grab("deployments", apps.list_namespaced_deployment, namespace)) is not None:
        raw.deployments = plain(r.items)
    if (r := grab("daemonsets", apps.list_namespaced_daemon_set, namespace)) is not None:
        raw.daemonsets = plain(r.items)
    if (r := grab("statefulsets", apps.list_namespaced_stateful_set, namespace)) is not None:
        raw.statefulsets = plain(r.items)

    m = grab(
        "metrics-server",
        custom.list_namespaced_custom_object,
        "metrics.k8s.io",
        "v1beta1",
        namespace,
        "pods",
    )
    if m is not None:
        raw.pod_metrics = m.get("items", [])
        nm = grab(
            "metrics-server",
            custom.list_cluster_custom_object,
            "metrics.k8s.io",
            "v1beta1",
            "nodes",
        )
        if nm is not None:
            raw.node_metrics = nm.get("items", [])

    v = grab("version", client.VersionApi(api).get_code)
    if v is not None:
        raw.version = v.git_version
    return raw

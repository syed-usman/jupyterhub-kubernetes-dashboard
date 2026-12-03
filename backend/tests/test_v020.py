"""Prometheus metrics, node-filtered pod listing, GPUs and image coverage (0.2.0)."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from test_app import demo_settings
from test_snapshot import NOW, make_raw, node, pod

from jupyterhub_k8s_dashboard import otel, prom
from jupyterhub_k8s_dashboard.app import create_app
from jupyterhub_k8s_dashboard.config import Settings
from jupyterhub_k8s_dashboard.k8s import ClusterReader, relevant_nodes, slim_pod
from jupyterhub_k8s_dashboard.snapshot import (
    build_image_pull,
    build_nodes,
    build_snapshot,
    gpus,
    pod_effective_requests,
    pod_resources,
)

# --- GPUs ----------------------------------------------------------------------


def gpu_pod(name="jupyter-gpu", node_name="gpu-1", limits=None, requests=None, **kw):
    p = pod(name, "singleuser-server", node=node_name, **kw)
    res = p["spec"]["containers"][0]["resources"]
    res["limits"].update(limits or {"nvidia.com/gpu": "1"})
    res["requests"].update(requests or {})
    return p


def gpu_node(name="gpu-1", count="2"):
    n = node(name, "user")
    n["status"]["allocatable"]["nvidia.com/gpu"] = count
    return n


def test_gpu_limit_alone_counts_as_request():
    req, lim = pod_resources(gpu_pod())
    assert req.gpu == 1 and lim.gpu == 1
    assert pod_effective_requests(gpu_pod()).gpu == 1


def test_gpu_kinds_and_none():
    assert gpus({"nvidia.com/mig-1g.10gb": "2", "amd.com/gpu": "1", "cpu": "4"}) == 3
    assert gpus({"cpu": "4"}) is None
    req, _ = pod_resources(pod("plain", "singleuser-server"))
    assert req.gpu is None
    assert pod_effective_requests(pod("plain", "singleuser-server")).gpu == 0


def test_node_gpu_allocatable_and_requested():
    raw = make_raw()
    raw.nodes.append(gpu_node())
    raw.node_pods = raw.pods + [gpu_pod(), gpu_pod("jupyter-gpu2")]
    by_name = {n.name: n for n in build_nodes(raw)}
    assert by_name["gpu-1"].allocatable.gpu == 2
    assert by_name["gpu-1"].requested.gpu == 2
    assert by_name["user-1"].allocatable.gpu is None


def test_slim_pod_keeps_gpu_limits():
    slim = slim_pod(gpu_pod())
    assert slim["spec"]["containers"][0]["resources"]["limits"]["nvidia.com/gpu"] == "1"
    assert pod_effective_requests(slim).gpu == 1


def test_gpu_idle_gauge():
    raw = make_raw()
    raw.nodes.append(gpu_node())
    gp = gpu_pod(ann={"hub.jupyter.org/username": "carol", "hub.jupyter.org/servername": ""})
    raw.pods.append(gp)
    raw.node_pods = list(raw.pods)
    users = [
        {
            "name": "carol",
            "servers": {
                "": {
                    "name": "",
                    "ready": True,
                    "started": "2026-12-03T08:00:00Z",
                    "last_activity": "2026-12-03T09:00:00Z",  # an hour before NOW
                }
            },
        }
    ]
    snap = build_snapshot(
        raw=raw,
        namespace="jhub",
        cull_timeout=3600,
        hub_users=users,
        hub_version=None,
        hub_metrics=None,
        sources={},
        now=NOW,
    )
    g = otel.gauges(snap)
    assert g["jupyterhub.servers.gpu_idle"] == [(1, {})]
    assert g["jupyterhub.user_nodes.gpu.allocatable"] == [(2, {"node": "gpu-1"})]


# --- image coverage ---------------------------------------------------------------


def test_custom_images_are_not_expected_when_a_puller_exists():
    raw = make_raw()
    custom = pod("jupyter-x", "singleuser-server")
    custom["spec"]["containers"][0]["image"] = "example.org/my-own:1"
    raw.pods.append(custom)
    status = build_image_pull(raw, build_nodes(raw))
    assert status is not None
    assert not any("my-own" in i for i in status.images)


def test_running_images_are_the_fallback_without_a_puller():
    raw = make_raw()
    raw.daemonsets = []
    status = build_image_pull(raw, build_nodes(raw))
    assert status is not None and status.images


# --- node selection and pod listing ----------------------------------------------


def test_relevant_nodes():
    other = node("other-team", "user")
    other["metadata"]["labels"] = {}
    unlabeled_hosting = node("plain", "user")
    unlabeled_hosting["metadata"]["labels"] = {}
    nodes = [node("core-1", "core"), other, unlabeled_hosting]
    keep = relevant_nodes(nodes, [pod("puller", "continuous-image-puller", node="plain")])
    assert keep == {"core-1", "plain"}
    # Nothing labelled and no hub pods anywhere: show everything rather than nothing.
    assert relevant_nodes([other], []) == {"other-team"}


class FakeCore:
    def __init__(self, nodes, pods):
        self.nodes, self.pods, self.selectors = nodes, pods, []

    @staticmethod
    def _page(items):
        return SimpleNamespace(items=items, metadata=SimpleNamespace(_continue=None))

    def list_node(self, **kw):
        self.selectors.append(("nodes", kw.get("label_selector")))
        return self._page(self.nodes)

    def list_namespaced_pod(self, ns, **kw):
        return self._page(self.pods)

    def list_pod_for_all_namespaces(self, **kw):
        self.selectors.append(("pods", kw["field_selector"]))
        return self._page(self.pods)

    def __getattr__(self, name):  # PVCs, events, ...: empty
        return lambda *a, **kw: self._page([])


def reader(core, **kw):
    r = ClusterReader.__new__(ClusterReader)
    r.namespace, r.timeout = "jhub", (5, 30)
    r.all_namespace_pods = kw.get("all_namespace_pods", True)
    r.node_selector = kw.get("node_selector", "")
    r.api = SimpleNamespace(sanitize_for_serialization=lambda items: items)
    r.core = r.apps = core
    r.custom = SimpleNamespace()  # metrics-server: absent
    r.versions = SimpleNamespace(get_code=lambda **kw: SimpleNamespace(git_version="v1.33"))
    return r


def test_lists_pods_per_relevant_node_only():
    other = node("other-team", "user")
    other["metadata"]["labels"] = {}
    core = FakeCore([node("user-1", "user"), other], [pod("hub", "hub", node="user-1")])
    raw = reader(core).fetch()
    assert [n["metadata"]["name"] for n in raw.nodes] == ["user-1"]
    pod_selectors = [s for kind, s in core.selectors if kind == "pods"]
    assert pod_selectors == ["spec.nodeName=user-1,status.phase!=Succeeded,status.phase!=Failed"]


def test_one_cluster_wide_list_when_every_node_matters():
    core = FakeCore([node("user-1", "user")], [pod("hub", "hub", node="user-1")])
    reader(core).fetch()
    assert [s for kind, s in core.selectors if kind == "pods"] == [
        "status.phase!=Succeeded,status.phase!=Failed"
    ]


def test_node_selector_is_passed_through():
    core = FakeCore([node("user-1", "user")], [])
    raw = reader(core, node_selector="pool=jupyter").fetch()
    assert ("nodes", "pool=jupyter") in core.selectors
    assert len(raw.nodes) == 1


def test_node_selector_setting(monkeypatch):
    monkeypatch.setenv("NODE_SELECTOR", "pool in (a,b)")
    monkeypatch.setenv("METRICS_ENABLED", "false")
    s = Settings()
    assert s.node_selector == "pool in (a,b)" and s.metrics_enabled is False


# --- Prometheus -------------------------------------------------------------------


def test_prom_names():
    assert prom.prom_name("jupyterhub.servers", "{server}") == "jupyterhub_dashboard_servers"
    assert (
        prom.prom_name("jupyterhub.spawn.duration.p95", "s")
        == "jupyterhub_dashboard_spawn_duration_p95_seconds"
    )


def test_metrics_endpoint_in_demo():
    with TestClient(create_app(demo_settings())) as client:
        r = client.get("/metrics")
        assert r.status_code == 200
        body = r.text
        assert 'jupyterhub_dashboard_servers{state="running"}' in body
        assert "jupyterhub_dashboard_user_nodes_gpu_allocatable" in body
        assert "jupyterhub_dashboard_source_up" in body
        assert "process_resident_memory_bytes" in body or "python_info" in body
        # Every family is declared even when it has no samples.
        for name, (unit, _) in otel.GAUGES.items():
            assert f"# TYPE {prom.prom_name(name, unit)} gauge" in body
        # No user names in metrics.
        snap = client.get("/api/snapshot").json()
        for server in snap["servers"]:
            assert server["user"] not in body


def test_metrics_can_be_disabled():
    with TestClient(create_app(demo_settings(metrics_enabled=False))) as client:
        assert client.get("/metrics").status_code == 404


def test_metrics_not_under_service_prefix():
    s = demo_settings(base_url="/services/dashboard/")
    with TestClient(create_app(s)) as client:
        assert client.get("/metrics").status_code == 200
        assert client.get("/services/dashboard/metrics").status_code == 404


def test_api_responses_are_gzipped():
    with TestClient(create_app(demo_settings())) as client:
        r = client.get("/api/snapshot", headers={"Accept-Encoding": "gzip"})
        assert r.headers.get("content-encoding") == "gzip"
        assert r.json()["servers"]

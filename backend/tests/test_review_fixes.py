"""Regression tests for the pre-release review: config, snapshot correctness, hub client."""

import httpx
import pytest
import respx
from test_snapshot import NOW, make_raw, pod

from jupyterhub_k8s_dashboard import otel
from jupyterhub_k8s_dashboard.config import Settings
from jupyterhub_k8s_dashboard.hub import HubClient
from jupyterhub_k8s_dashboard.k8s import ClusterRaw, slim_pod
from jupyterhub_k8s_dashboard.models import SourceStatus
from jupyterhub_k8s_dashboard.snapshot import (
    _chart_info,
    build_snapshot,
    pod_effective_requests,
    quantity,
)

OK = {k: SourceStatus(ok=True) for k in ("kubernetes", "hub_api", "hub_metrics")}


def snap(raw, hub_users, **kw):
    kw.setdefault("cull_timeout", 3600)
    return build_snapshot(
        raw=raw,
        namespace="jhub",
        hub_users=hub_users,
        hub_version="5.5.5",
        hub_metrics=None,
        sources=OK,
        now=NOW,
        **kw,
    )


def server(ready=True):
    return {"ready": ready, "pending": None, "started": None, "last_activity": None}


# --- configuration ---------------------------------------------------------------


def test_auth_defaults_to_jupyterhub_except_in_demo(monkeypatch):
    monkeypatch.delenv("DASHBOARD_AUTH", raising=False)
    assert Settings().auth == "jupyterhub"
    assert Settings(demo=True).auth == "none"
    assert Settings(demo=True, auth="jupyterhub").auth == "jupyterhub"


def test_generic_env_names_are_ignored(monkeypatch):
    for name, value in {"AUTH": "none", "BASE_URL": "/x/", "COOKIE_SECRET": "s"}.items():
        monkeypatch.setenv(name, value)
    s = Settings()
    assert s.auth == "jupyterhub"
    assert s.base_url == "/"
    assert s.cookie_secret == ""


def test_hub_public_prefix_follows_base_url(monkeypatch):
    monkeypatch.setenv("JUPYTERHUB_BASE_URL", "/jupyter")
    assert Settings().hub_public_prefix == "/jupyter/hub/"
    monkeypatch.setenv("JUPYTERHUB_BASE_URL_HUB", "/elsewhere/hub")
    assert Settings().hub_public_prefix == "/elsewhere/hub/"


# --- snapshot correctness --------------------------------------------------------


def test_bad_quantity_is_ignored_not_fatal():
    assert quantity("1.5.0") is None
    raw = make_raw()
    raw.pods[2]["spec"]["containers"][0]["resources"]["requests"]["cpu"] = "lots"
    raw.node_pods = raw.pods
    s = snap(raw, None)
    alice = next(x for x in s.servers if x.user == "alice")
    assert alice.pod.requests.cpu is None


def test_effective_requests_follow_the_scheduler():
    p = {
        "spec": {
            "containers": [
                {"resources": {"requests": {"cpu": "100m", "memory": "100Mi"}}},
                {"resources": {"requests": {"cpu": "100m"}}},
            ],
            "initContainers": [
                {"resources": {"requests": {"cpu": "1", "memory": "50Mi"}}},  # init peak
                {"restartPolicy": "Always", "resources": {"requests": {"cpu": "50m"}}},  # sidecar
            ],
            "overhead": {"cpu": "10m", "memory": "1Mi"},
        }
    }
    r = pod_effective_requests(p)
    # cpu: max(0.2 + 0.05, 1.0) + 0.01; memory: max(100Mi, 50Mi) + 1Mi
    assert r.cpu == pytest.approx(1.01)
    assert r.memory == 101 * 2**20


def test_slim_pod_drops_everything_but_requests():
    p = pod("x", "other", req=("1", "1Gi"))
    p["spec"]["containers"][0]["env"] = [{"name": "PASSWORD", "value": "hunter2"}]
    p["metadata"]["annotations"] = {"secret": "x"}
    slim = slim_pod(p)
    assert "hunter2" not in repr(slim) and "secret" not in repr(slim)
    assert slim["spec"]["containers"][0]["resources"]["requests"] == {"cpu": "1", "memory": "1Gi"}
    assert slim["metadata"]["labels"] == {"component": "other"}


def test_pods_the_hub_does_not_know_are_orphaned():
    raw = make_raw()
    users = [{"name": "alice", "servers": {"": server()}}]  # bob's pod is unknown to the hub
    s = snap(raw, users)
    states = {x.user: x.state for x in s.servers}
    assert states == {"alice": "running", "bob": "orphaned"}
    assert otel.gauges(s)["jupyterhub.servers"][3] == (1, {"state": "orphaned"})


def test_missing_read_servers_scope_is_reported():
    raw = make_raw()
    s = snap(raw, [{"name": "alice"}, {"name": "bob"}])  # no "servers" key at all
    assert not s.sources["hub_api"].ok
    assert "read:servers" in s.sources["hub_api"].error


def test_named_server_volume_comes_from_its_pod():
    raw = make_raw()
    named = pod(
        "jupyter-alice--gpu",
        "singleuser-server",
        ann={"hub.jupyter.org/username": "alice", "hub.jupyter.org/servername": "gpu"},
        claim="claim-alice-gpu",
    )
    raw.pods.append(named)
    raw.pvcs.append(
        {
            "metadata": {
                "name": "claim-alice-gpu",
                "annotations": {"hub.jupyter.org/username": "alice"},
            },
            "spec": {"resources": {"requests": {"storage": "1Gi"}}},
            "status": {"phase": "Bound"},
        }
    )
    users = [{"name": "alice", "servers": {"": server(), "gpu": server()}}]
    vols = {(x.user, x.server_name): x.volume for x in snap(raw, users).servers}
    assert vols[("alice", "")] == "claim-alice"
    assert vols[("alice", "gpu")] == "claim-alice-gpu"


def test_escaped_username_label_is_not_trusted():
    raw = ClusterRaw(
        pods=[pod("jupyter-a-2eb", "singleuser-server", ann={})],
    )
    raw.pods[0]["metadata"]["labels"]["hub.jupyter.org/username"] = "a-2eb"
    s = snap(raw, [{"name": "a.b", "servers": {}}])
    assert [(x.user, x.state) for x in s.servers] == [("jupyter-a-2eb", "orphaned")]


def test_active_users_and_full_name_list():
    raw = make_raw()
    active = [{"name": "alice", "servers": {"": server()}}]
    s = snap(raw, active, hub_user_names={"alice", "bob", "carol"})
    assert s.total_users == 3
    # bob still exists, so his volume is not orphaned even though he has no active server
    assert not any(v.orphaned for v in s.volumes if v.user == "bob")


def test_dev_chart_version():
    raw = ClusterRaw(
        deployments=[
            {
                "metadata": {
                    "labels": {"component": "hub", "chart": "jupyterhub-4.1.0-0.dev.git.6957.h0e7"}
                }
            }
        ]
    )
    assert _chart_info(raw)[1] == "4.1.0-0.dev.git.6957.h0e7"


def test_cull_disabled_reports_no_near_cull():
    s = snap(make_raw(), [{"name": "alice", "servers": {"": server()}}], cull_timeout=0)
    assert otel.gauges(s)["jupyterhub.servers.near_cull"] == []


# --- hub client --------------------------------------------------------------------


@respx.mock
async def test_users_pagination_and_active_filter():
    api = "http://hub/hub/api"
    page1 = {"items": [{"name": "a"}], "_pagination": {"next": {"offset": 1}}}
    page2 = {"items": [{"name": "b"}], "_pagination": {"next": None}}
    route = respx.get(f"{api}/users").mock(
        side_effect=[httpx.Response(200, json=page1), httpx.Response(200, json=page2)]
    )
    hub = HubClient(api, "http://hub/hub", "t")
    assert [u["name"] for u in await hub.users()] == ["a", "b"]
    assert route.calls[1].request.url.params["offset"] == "1"

    route.mock(return_value=httpx.Response(200, json=[{"name": "old"}]))  # pre-2.0 hub
    assert await hub.users(state="active") == [{"name": "old"}]
    assert route.calls[-1].request.url.params["state"] == "active"
    await hub.aclose()


@respx.mock
async def test_user_lookup():
    api = "http://hub/hub/api"
    respx.get(f"{api}/users/a%2Fb").mock(return_value=httpx.Response(200, json={"name": "a/b"}))
    respx.get(f"{api}/users/gone").mock(return_value=httpx.Response(404))
    hub = HubClient(api, "http://hub/hub", "t")
    assert (await hub.user("a/b"))["name"] == "a/b"
    assert await hub.user("gone") is None
    await hub.aclose()

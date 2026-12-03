from fastapi.testclient import TestClient

from jupyterhub_k8s_dashboard import otel
from jupyterhub_k8s_dashboard.app import create_app
from jupyterhub_k8s_dashboard.config import Settings


def demo_settings(**kw):
    return Settings(demo=True, history_hours=0.5, poll_interval=60, **kw)


def test_demo_api_without_auth():
    with TestClient(create_app(demo_settings())) as client:
        r = client.get("/api/snapshot")
        assert r.status_code == 200
        body = r.json()
        assert body["demo"] is True
        assert body["deployment"]["chart_version"] == "4.4.5"
        assert body["servers"]
        h = client.get("/api/history").json()
        assert len(h) >= 30
        assert client.get("/healthz").json() == {"ok": True}


def test_base_url_prefix():
    s = demo_settings(base_url="/services/dashboard")
    assert s.base_url == "/services/dashboard/"
    with TestClient(create_app(s)) as client:
        assert client.get("/services/dashboard/api/snapshot").status_code == 200
        assert client.get("/api/snapshot").status_code == 404
        r = client.get("/services/dashboard", follow_redirects=False)
        assert r.headers["location"] == "/services/dashboard/"


def test_jupyterhub_auth_required():
    s = demo_settings(
        auth="jupyterhub",
        base_url="/services/dashboard/",
        hub_api_token="secret-token",
        oauth_client_id="service-dashboard",
    )
    with TestClient(create_app(s)) as client:
        assert client.get("/services/dashboard/api/snapshot").status_code == 401
        r = client.get("/services/dashboard/", follow_redirects=False)
        assert r.status_code == 307
        loc = r.headers["location"]
        assert loc.startswith("/hub/api/oauth2/authorize?")
        assert "client_id=service-dashboard" in loc
        assert "redirect_uri=%2Fservices%2Fdashboard%2Foauth_callback" in loc
        # A callback without the matching state cookie is rejected
        bad = client.get("/services/dashboard/oauth_callback?code=x&state=y")
        assert bad.status_code == 400
        # Health checks stay open for the kubelet
        assert client.get("/healthz").status_code == 200


def test_allow_lists():
    from jupyterhub_k8s_dashboard.auth import HubAuth

    a = HubAuth(Settings(auth="jupyterhub", allowed_users="ada", allowed_groups="staff,ops"))
    assert a.allowed({"name": "ada", "groups": []})
    assert a.allowed({"name": "x", "groups": ["ops"]})
    assert not a.allowed({"name": "x", "groups": ["students"]})
    assert HubAuth(Settings(auth="jupyterhub")).allowed({"name": "anyone"})


def test_otel_gauges_from_demo():
    with TestClient(create_app(demo_settings())) as client:
        snap = client.app.state.collector.snapshot
    g = otel.gauges(snap)
    assert set(g) == set(otel.GAUGES)
    assert g["jupyterhub.volumes.orphaned"] == [(3, {})]
    states = {attrs["state"]: v for v, attrs in g["jupyterhub.servers"]}
    assert states["running"] > 0
    assert any(v > 0 for v, _ in g["jupyterhub.components.unready"])
    assert g["jupyterhub.spawn.duration.p95"]

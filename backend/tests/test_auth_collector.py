"""OAuth login, session re-checks, and collector failure handling."""

import asyncio
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from jupyterhub_k8s_dashboard import collector as collector_mod
from jupyterhub_k8s_dashboard.app import create_app
from jupyterhub_k8s_dashboard.auth import SESSION_COOKIE, HubAuth
from jupyterhub_k8s_dashboard.config import Settings

PREFIX = "/services/dashboard/"
HUB_API = "http://hub:8081/hub/api"


def auth_settings(**kw):
    return Settings(
        demo=True,
        auth="jupyterhub",
        base_url=PREFIX,
        hub_api_url=HUB_API,
        hub_api_token="service-token",
        history_hours=0.1,
        poll_interval=60,
        **kw,
    )


def start_login(client):
    r = client.get(PREFIX, follow_redirects=False)
    assert r.status_code == 307
    return parse_qs(urlsplit(r.headers["location"]).query)["state"][0]


@pytest.fixture
def hub():
    with respx.mock(assert_all_called=False) as router:
        router.route(host="testserver").pass_through()
        yield router


def mock_login(hub, user):
    hub.post(f"{HUB_API}/oauth2/token").mock(
        return_value=httpx.Response(200, json={"access_token": "user-token"})
    )
    hub.get(f"{HUB_API}/user").mock(return_value=httpx.Response(200, json=user))


def test_full_login_sets_a_secure_session(hub):
    mock_login(hub, {"name": "ada", "admin": True, "groups": ["staff"]})
    with TestClient(create_app(auth_settings())) as client:
        state = start_login(client)
        r = client.get(
            f"{PREFIX}oauth_callback?code=c&state={state}",
            headers={"x-forwarded-proto": "https"},
            follow_redirects=False,
        )
        assert r.status_code == 307
        assert r.headers["location"] == PREFIX
        cookie = r.headers["set-cookie"]
        assert SESSION_COOKIE in cookie and "HttpOnly" in cookie and "Secure" in cookie
        assert "user-token" not in cookie  # the OAuth token is never stored
        client.cookies.set(SESSION_COOKIE, r.cookies[SESSION_COOKIE])
        assert client.get(f"{PREFIX}api/snapshot").status_code == 200
        me = client.get(f"{PREFIX}api/me").json()
        assert me["name"] == "ada" and me["admin"] is True


@pytest.mark.parametrize(
    ("token", "user", "status"),
    [
        (httpx.Response(400, json={"error": "invalid_grant"}), None, 403),
        (httpx.Response(200, json={}), None, 403),
        (httpx.Response(200, json={"access_token": "t"}), httpx.Response(403), 403),
        (httpx.ConnectError("refused"), None, 502),
    ],
)
def test_callback_errors_are_clear(hub, token, user, status):
    route = hub.post(f"{HUB_API}/oauth2/token")
    route.mock(side_effect=token) if isinstance(token, Exception) else route.mock(
        return_value=token
    )
    if user is not None:
        hub.get(f"{HUB_API}/user").mock(return_value=user)
    with TestClient(create_app(auth_settings())) as client:
        state = start_login(client)
        r = client.get(f"{PREFIX}oauth_callback?code=c&state={state}", follow_redirects=False)
        assert r.status_code == status


def test_allow_list_and_admin_only_reject_at_login(hub):
    mock_login(hub, {"name": "student", "admin": False, "groups": ["students"]})
    for kw in ({"allowed_groups": ["staff"]}, {"admin_only": True}):
        with TestClient(create_app(auth_settings(**kw))) as client:
            state = start_login(client)
            r = client.get(f"{PREFIX}oauth_callback?code=c&state={state}", follow_redirects=False)
            assert r.status_code == 403


def test_safe_next():
    a = HubAuth(auth_settings())
    assert a.safe_next(f"{PREFIX}x") == f"{PREFIX}x"
    for bad in ("//evil.com/", "https://evil.com/services/dashboard/", "/elsewhere", None):
        assert a.safe_next(bad) == PREFIX
    root = HubAuth(Settings(auth="jupyterhub", base_url="/"))
    assert root.safe_next("//evil.com") == "/"
    assert root.safe_next("/\\evil.com") == "/"


# --- session re-checks --------------------------------------------------------------


def request_with(auth: HubAuth, user: dict) -> Request:
    cookie = f"{SESSION_COOKIE}={auth._signer.dumps(user)}"
    return Request({"type": "http", "headers": [(b"cookie", cookie.encode())]})


async def test_deleted_user_loses_access():
    async def lookup(name):
        return None

    a = HubAuth(auth_settings(), lookup=lookup)
    assert await a.authenticate(request_with(a, {"name": "ada", "admin": True})) is None


async def test_lost_admin_rights_take_effect():
    async def lookup(name):
        return {"name": name, "admin": False, "groups": []}

    a = HubAuth(auth_settings(admin_only=True), lookup=lookup)
    with pytest.raises(HTTPException) as e:
        await a.authenticate(request_with(a, {"name": "ada", "admin": True}))
    assert e.value.status_code == 403


async def test_recheck_is_cached_and_survives_hub_outage():
    calls = []

    async def lookup(name):
        calls.append(name)
        if len(calls) > 1:
            raise httpx.ConnectError("down")
        return {"name": name, "admin": False, "groups": ["staff"]}

    a = HubAuth(auth_settings(allowed_groups=["staff"]), lookup=lookup)
    req = request_with(a, {"name": "ada", "groups": []})
    assert (await a.authenticate(req))["groups"] == ["staff"]
    assert (await a.authenticate(req))["groups"] == ["staff"]
    assert calls == ["ada"]  # cached within session_recheck
    a._checked["ada"] = (time.monotonic() - 10_000, a._checked["ada"][1])
    with pytest.raises(HTTPException):  # hub down: keep the cookie's (stale) groups
        await a.authenticate(req)


# --- collector -------------------------------------------------------------------------


class FakeReader:
    def __init__(self, *a, delay=0.0, fail=False, **kw):
        self.delay, self.fail = delay, fail

    def fetch(self):
        if self.fail:
            raise RuntimeError("API server down")
        time.sleep(self.delay)
        return collector_mod.__dict__.get("ClusterRaw", None)

    def close(self):
        pass


def patched(monkeypatch, reader):
    from jupyterhub_k8s_dashboard import k8s

    monkeypatch.setattr(k8s, "load_kube_config", lambda: None)
    monkeypatch.setattr(k8s, "ClusterReader", lambda *a, **kw: reader)


async def test_first_refresh_failure_does_not_crash(monkeypatch):
    patched(monkeypatch, FakeReader(fail=True))
    c = collector_mod.Collector(Settings(hub_api_token="t", poll_interval=3600))
    await c.start()  # must not raise
    assert c.snapshot is None and c.is_stale()
    await c.stop()


async def test_hung_poll_times_out(monkeypatch):
    patched(monkeypatch, FakeReader(delay=2))

    class Quick(collector_mod.Collector):
        poll_timeout = 0.2

    c = Quick(Settings(hub_api_token="t", poll_interval=3600))
    c.hub = collector_mod.HubClient(HUB_API, "http://hub:8081/hub", "t")
    c._reader = FakeReader(delay=2)
    with pytest.raises(TimeoutError):
        await c.refresh()
    await c.hub.aclose()
    await asyncio.sleep(0)


def test_staleness():
    c = collector_mod.Collector(Settings(poll_interval=15))
    assert c.is_stale()
    c.last_success = time.monotonic()
    assert not c.is_stale()
    c.last_success = time.monotonic() - c.stale_after - 1
    assert c.is_stale()

"""Log in with JupyterHub (OAuth 2), the way any JupyterHub service does.

JupyterHub itself decides who may use the dashboard: a user needs the
``access:services!service=dashboard`` scope, which admins have by default and which
you can grant to others with ``hub.loadRoles``. ``DASHBOARD_ADMIN_ONLY`` and the
optional allow-lists narrow that further.

Sessions are short (``DASHBOARD_SESSION_MAX_AGE``, one hour by default; logging in again
is a silent redirect), and every ``DASHBOARD_SESSION_RECHECK`` seconds the user is looked
up again with the service token, so deleted users, lost admin rights and changed groups
take effect within minutes rather than at the next login.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .config import Settings

log = logging.getLogger(__name__)

SESSION_COOKIE = "jhdash-session"
STATE_COOKIE = "jhdash-oauth-state"
STATE_MAX_AGE = 600

UserLookup = Callable[[str], Awaitable[dict[str, Any] | None]]


class HubAuth:
    def __init__(self, settings: Settings, lookup: UserLookup | None = None):
        self.s = settings
        self.lookup = lookup  # fetches a user's current model from the hub
        self._checked: dict[str, tuple[float, dict[str, Any]]] = {}
        secret = (
            settings.cookie_secret
            or hashlib.sha256(
                ("jhdash:" + (settings.hub_api_token or secrets.token_hex(32))).encode()
            ).hexdigest()
        )
        self._signer = URLSafeTimedSerializer(secret, salt="jhdash-session")

    @property
    def enabled(self) -> bool:
        return self.s.auth == "jupyterhub"

    @property
    def redirect_uri(self) -> str:
        return f"{self.s.base_url}oauth_callback"

    # --- policy ------------------------------------------------------------

    def allowed(self, user: dict[str, Any]) -> bool:
        if self.s.admin_only and not user.get("admin"):
            return False
        if not (self.s.allowed_users or self.s.allowed_groups):
            return True
        if user.get("name") in self.s.allowed_users:
            return True
        return bool(set(user.get("groups") or []) & set(self.s.allowed_groups))

    def _secure(self, request: Request) -> bool:
        if self.s.cookie_secure != "auto":
            return self.s.cookie_secure == "true"
        return request.headers.get("x-forwarded-proto", request.url.scheme) == "https"

    # --- sessions ----------------------------------------------------------

    def _session(self, request: Request) -> dict[str, Any] | None:
        cookie = request.cookies.get(SESSION_COOKIE)
        if not cookie:
            return None
        try:
            return self._signer.loads(cookie, max_age=self.s.session_max_age)
        except BadSignature:
            return None

    async def _refresh(self, user: dict[str, Any]) -> dict[str, Any] | None:
        """Re-read the user from the hub at most every `session_recheck` seconds."""
        if self.lookup is None:
            return user
        name = user["name"]
        now = time.monotonic()
        cached = self._checked.get(name)
        if cached and now - cached[0] < self.s.session_recheck:
            model = cached[1]
        else:
            try:
                model = await self.lookup(name)
            except Exception:  # noqa: BLE001 - hub briefly unreachable: keep the session
                log.warning("Could not re-check user %s with the hub", name, exc_info=True)
                return user
            if model is None:
                self._checked.pop(name, None)
                return None
            self._checked[name] = (now, model)
        return {
            **user,
            "admin": bool(model.get("admin")),
            "groups": list(model.get("groups") or []),
        }

    async def authenticate(self, request: Request) -> dict[str, Any] | None:
        """The current user; None if not logged in; 403 if logged in but not allowed."""
        if not self.enabled:
            return {"name": None, "auth": "none"}
        user = self._session(request)
        if user is None:
            return None
        user = await self._refresh(user)
        if user is None:
            return None
        if not self.allowed(user):
            raise HTTPException(status_code=403, detail="You are not allowed to use this dashboard")
        return user

    async def require_user(self, request: Request) -> dict[str, Any]:
        user = await self.authenticate(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Not logged in")
        return user

    # --- OAuth -------------------------------------------------------------

    def login_redirect(self, request: Request, next_url: str) -> RedirectResponse:
        state = secrets.token_urlsafe(24)
        query = urlencode(
            {
                "client_id": self.s.oauth_client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "state": state,
            }
        )
        resp = RedirectResponse(f"{self.s.hub_public_prefix}api/oauth2/authorize?{query}")
        resp.set_cookie(
            STATE_COOKIE,
            self._signer.dumps({"state": state, "next": next_url}),
            max_age=STATE_MAX_AGE,
            httponly=True,
            samesite="lax",
            path=self.s.base_url,
            secure=self._secure(request),
        )
        return resp

    def safe_next(self, next_url: str | None) -> str:
        """Only ever redirect to a path under our own prefix."""
        base = self.s.base_url
        if not next_url or not next_url.startswith(base) or next_url.startswith("//"):
            return base
        parts = urlsplit(next_url)
        if parts.scheme or parts.netloc or "\\" in next_url:
            return base
        return next_url

    async def callback(self, request: Request) -> RedirectResponse:
        code = request.query_params.get("code")
        state = request.query_params.get("state")
        try:
            saved = self._signer.loads(request.cookies.get(STATE_COOKIE, ""), max_age=STATE_MAX_AGE)
        except BadSignature:
            saved = None
        if not code or not saved or not secrets.compare_digest(saved["state"], state or ""):
            raise HTTPException(status_code=400, detail="OAuth state mismatch; try again")

        api = self.s.hub_api_url.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                token_resp = await client.post(
                    f"{api}/oauth2/token",
                    data={
                        "client_id": self.s.oauth_client_id,
                        "client_secret": self.s.hub_api_token,
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": self.redirect_uri,
                    },
                )
                access_token = (
                    token_resp.json().get("access_token") if token_resp.status_code == 200 else None
                )
                if not access_token:
                    log.warning("Hub refused the OAuth code: HTTP %s", token_resp.status_code)
                    raise HTTPException(status_code=403, detail="JupyterHub refused the login")
                user_resp = await client.get(
                    f"{api}/user", headers={"Authorization": f"token {access_token}"}
                )
                if user_resp.status_code != 200:
                    log.warning("Hub /user answered HTTP %s", user_resp.status_code)
                    raise HTTPException(status_code=403, detail="JupyterHub refused the login")
                model = user_resp.json()
        except httpx.HTTPError as e:
            log.warning("Could not reach the hub during login: %s", e)
            raise HTTPException(
                status_code=502, detail="Could not reach JupyterHub to finish the login"
            ) from e
        except ValueError as e:  # invalid JSON
            raise HTTPException(status_code=502, detail="Unexpected answer from JupyterHub") from e

        user = {
            "name": model.get("name"),
            "admin": bool(model.get("admin")),
            "groups": list(model.get("groups") or []),
            "auth": "jupyterhub",
        }
        if not user["name"]:
            raise HTTPException(status_code=403, detail="JupyterHub refused the login")
        if not self.allowed(user):
            raise HTTPException(status_code=403, detail="You are not allowed to use this dashboard")
        self._checked[user["name"]] = (time.monotonic(), model)

        resp = RedirectResponse(self.safe_next(saved.get("next")))
        resp.delete_cookie(STATE_COOKIE, path=self.s.base_url)
        resp.set_cookie(
            SESSION_COOKIE,
            self._signer.dumps(user),
            max_age=self.s.session_max_age,
            httponly=True,
            samesite="lax",
            path=self.s.base_url,
            secure=self._secure(request),
        )
        return resp

"""Log in with JupyterHub (OAuth 2), the way any JupyterHub service does.

JupyterHub itself decides who may use the dashboard: a user needs the
``access:services!service=dashboard`` scope, which admins have by default and which
you can grant to others with ``hub.loadRoles``. The optional allow-lists below narrow
that further.
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .config import Settings

SESSION_COOKIE = "jhdash-session"
STATE_COOKIE = "jhdash-oauth-state"
SESSION_MAX_AGE = 12 * 3600


class HubAuth:
    def __init__(self, settings: Settings):
        self.s = settings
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

    def current_user(self, request: Request) -> dict[str, Any] | None:
        if not self.enabled:
            return {"name": None, "auth": "none"}
        cookie = request.cookies.get(SESSION_COOKIE)
        if not cookie:
            return None
        try:
            return self._signer.loads(cookie, max_age=SESSION_MAX_AGE)
        except BadSignature:
            return None

    def require_user(self, request: Request) -> dict[str, Any]:
        user = self.current_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="Not logged in")
        return user

    def login_redirect(self, next_url: str) -> RedirectResponse:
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
            max_age=600,
            httponly=True,
            samesite="lax",
            path=self.s.base_url,
        )
        return resp

    def allowed(self, user: dict[str, Any]) -> bool:
        if not (self.s.allowed_users or self.s.allowed_groups):
            return True
        if user.get("name") in self.s.allowed_users:
            return True
        return bool(set(user.get("groups") or []) & set(self.s.allowed_groups))

    async def callback(self, request: Request) -> RedirectResponse:
        code = request.query_params.get("code")
        state = request.query_params.get("state")
        try:
            saved = self._signer.loads(request.cookies.get(STATE_COOKIE, ""), max_age=600)
        except BadSignature:
            saved = None
        if not code or not saved or not secrets.compare_digest(saved["state"], state or ""):
            raise HTTPException(status_code=400, detail="OAuth state mismatch; try again")

        async with httpx.AsyncClient(timeout=10) as client:
            token_resp = await client.post(
                f"{self.s.hub_api_url.rstrip('/')}/oauth2/token",
                data={
                    "client_id": self.s.oauth_client_id,
                    "client_secret": self.s.hub_api_token,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                },
            )
            if token_resp.status_code != 200:
                raise HTTPException(status_code=403, detail="JupyterHub refused the login")
            access_token = token_resp.json()["access_token"]
            user_resp = await client.get(
                f"{self.s.hub_api_url.rstrip('/')}/user",
                headers={"Authorization": f"token {access_token}"},
            )
            user_resp.raise_for_status()
            model = user_resp.json()

        user = {
            "name": model.get("name"),
            "admin": bool(model.get("admin")),
            "groups": list(model.get("groups") or []),
            "auth": "jupyterhub",
        }
        if not self.allowed(user):
            raise HTTPException(status_code=403, detail="You are not allowed to use this dashboard")

        next_url = saved.get("next") or self.s.base_url
        if not next_url.startswith(self.s.base_url):  # never redirect off-site
            next_url = self.s.base_url
        resp = RedirectResponse(next_url)
        resp.delete_cookie(STATE_COOKIE, path=self.s.base_url)
        resp.set_cookie(
            SESSION_COOKIE,
            self._signer.dumps(user),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="lax",
            path=self.s.base_url,
            secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
        )
        return resp

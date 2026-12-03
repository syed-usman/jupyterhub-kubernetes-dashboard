"""Runtime configuration, read from environment variables.

The names line up with what a JupyterHub service normally receives
(``JUPYTERHUB_API_URL``, ``JUPYTERHUB_API_TOKEN``, ...) so the dashboard can be
registered under ``hub.services`` in a Zero to JupyterHub config without extra glue.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_SA_NAMESPACE = Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")


def _default_namespace() -> str:
    try:
        return _SA_NAMESPACE.read_text().strip()
    except OSError:
        return "jupyterhub"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    # --- JupyterHub -------------------------------------------------------
    hub_api_url: str = Field(
        "http://hub:8081/hub/api",
        validation_alias=AliasChoices("JUPYTERHUB_API_URL", "hub_api_url"),
    )
    hub_api_token: str = Field(
        "", validation_alias=AliasChoices("JUPYTERHUB_API_TOKEN", "hub_api_token")
    )
    # Public path of the hub, used for the browser-side OAuth redirect.
    hub_public_prefix: str = Field(
        "/hub/", validation_alias=AliasChoices("JUPYTERHUB_BASE_URL_HUB", "hub_public_prefix")
    )

    # --- Service / auth ---------------------------------------------------
    # Path the dashboard is served under, e.g. /services/dashboard/
    base_url: str = Field(
        "/", validation_alias=AliasChoices("JUPYTERHUB_SERVICE_PREFIX", "BASE_URL", "base_url")
    )
    auth: Literal["jupyterhub", "none"] = Field(
        "none", validation_alias=AliasChoices("DASHBOARD_AUTH", "auth")
    )
    oauth_client_id: str = Field(
        "service-dashboard",
        validation_alias=AliasChoices("JUPYTERHUB_CLIENT_ID", "oauth_client_id"),
    )
    cookie_secret: str = Field(
        "", validation_alias=AliasChoices("DASHBOARD_COOKIE_SECRET", "cookie_secret")
    )
    allowed_users: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias=AliasChoices("DASHBOARD_ALLOWED_USERS", "allowed_users"),
    )
    allowed_groups: Annotated[list[str], NoDecode] = Field(
        default_factory=list,
        validation_alias=AliasChoices("DASHBOARD_ALLOWED_GROUPS", "allowed_groups"),
    )

    # --- Kubernetes -------------------------------------------------------
    namespace: str = Field(
        default_factory=_default_namespace, validation_alias=AliasChoices("NAMESPACE", "namespace")
    )

    # --- Behaviour --------------------------------------------------------
    # Seconds of inactivity before jupyterhub-idle-culler stops a server (Z2JH cull.timeout).
    cull_timeout: int = Field(3600, validation_alias=AliasChoices("CULL_TIMEOUT", "cull_timeout"))
    poll_interval: float = Field(
        15.0, validation_alias=AliasChoices("POLL_INTERVAL", "poll_interval")
    )
    history_hours: float = Field(
        6.0, validation_alias=AliasChoices("HISTORY_HOURS", "history_hours")
    )
    event_window_minutes: int = Field(
        120, validation_alias=AliasChoices("EVENT_WINDOW_MINUTES", "event_window_minutes")
    )
    demo: bool = Field(False, validation_alias=AliasChoices("DEMO", "demo"))

    @field_validator("base_url", "hub_public_prefix")
    @classmethod
    def _slashes(cls, v: str) -> str:
        v = "/" + v.strip("/")
        return v if v == "/" else v + "/"

    @field_validator("allowed_users", "allowed_groups", mode="before")
    @classmethod
    def _csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @property
    def hub_base_url(self) -> str:
        """Internal hub URL without the trailing /api, e.g. http://hub:8081/hub."""
        url = self.hub_api_url.rstrip("/")
        return url[: -len("/api")] if url.endswith("/api") else url


@lru_cache
def get_settings() -> Settings:
    return Settings()

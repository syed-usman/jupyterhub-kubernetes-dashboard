"""Runtime configuration, read from environment variables.

The names line up with what a JupyterHub service normally receives
(``JUPYTERHUB_API_URL``, ``JUPYTERHUB_API_TOKEN``, ...) so the dashboard can be
registered under ``hub.services`` in a Zero to JupyterHub config without extra glue.

Only the upper-case names below are read from the environment. In code (and tests) the
field names can be passed as keyword arguments.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_SA_NAMESPACE = Path("/var/run/secrets/kubernetes.io/serviceaccount/namespace")


def _default_namespace() -> str:
    try:
        return _SA_NAMESPACE.read_text().strip()
    except OSError:
        return "jupyterhub"


def _env(*names: str) -> AliasChoices:
    return AliasChoices(*names)


def _slashes(v: str) -> str:
    v = "/" + v.strip("/")
    return v if v == "/" else v + "/"


class Settings(BaseSettings):
    # populate_by_name lets code pass field names as keyword arguments. It would also make
    # bare field names (AUTH, DEMO, BASE_URL...) count as environment variables; the
    # unusual prefix keeps those from being picked up by accident.
    model_config = SettingsConfigDict(
        extra="ignore", populate_by_name=True, env_prefix="JHDASH_FIELD_"
    )

    # --- JupyterHub -------------------------------------------------------
    hub_api_url: str = Field("http://hub:8081/hub/api", validation_alias=_env("JUPYTERHUB_API_URL"))
    hub_api_token: str = Field("", validation_alias=_env("JUPYTERHUB_API_TOKEN"))
    # The hub's public base URL (JupyterHub's own `base_url`), e.g. / or /jupyter/.
    hub_base_url: str = Field("/", validation_alias=_env("JUPYTERHUB_BASE_URL"))
    # Public path of the hub itself, used for the browser-side OAuth redirect.
    # Defaults to <hub_base_url>hub/.
    hub_public_prefix: str = Field("", validation_alias=_env("JUPYTERHUB_BASE_URL_HUB"))

    # --- Service / auth ---------------------------------------------------
    # Path the dashboard is served under, e.g. /services/dashboard/
    base_url: str = Field("/", validation_alias=_env("JUPYTERHUB_SERVICE_PREFIX"))
    # "jupyterhub" (default) or "none". Demo mode defaults to "none".
    auth: Literal["jupyterhub", "none"] | None = Field(
        None, validation_alias=_env("DASHBOARD_AUTH")
    )
    oauth_client_id: str = Field("service-dashboard", validation_alias=_env("JUPYTERHUB_CLIENT_ID"))
    cookie_secret: str = Field("", validation_alias=_env("DASHBOARD_COOKIE_SECRET"))
    # "auto": secure cookies when the request arrived over HTTPS (X-Forwarded-Proto).
    cookie_secure: Literal["auto", "true", "false"] = Field(
        "auto", validation_alias=_env("DASHBOARD_COOKIE_SECURE")
    )
    session_max_age: int = Field(3600, validation_alias=_env("DASHBOARD_SESSION_MAX_AGE"))
    # How often a logged-in user is re-checked against the hub (exists, admin, groups).
    session_recheck: int = Field(300, validation_alias=_env("DASHBOARD_SESSION_RECHECK"))
    admin_only: bool = Field(False, validation_alias=_env("DASHBOARD_ADMIN_ONLY"))
    allowed_users: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias=_env("DASHBOARD_ALLOWED_USERS")
    )
    allowed_groups: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias=_env("DASHBOARD_ALLOWED_GROUPS")
    )

    # --- Kubernetes -------------------------------------------------------
    namespace: str = Field(default_factory=_default_namespace, validation_alias=_env("NAMESPACE"))
    # List pods in all namespaces to compute each node's requested resources. Needs the
    # chart's cluster-wide pod permission; without it only the hub namespace is counted.
    all_namespace_pods: bool = Field(True, validation_alias=_env("READ_ALL_NAMESPACE_PODS"))
    # Seconds to wait for one Kubernetes API response.
    k8s_timeout: float = Field(30.0, validation_alias=_env("K8S_REQUEST_TIMEOUT"))
    # Label selector for the nodes to show, e.g. "cloud.google.com/gke-nodepool in (core,user)".
    # Empty: nodes labelled hub.jupyter.org/node-purpose, plus any node running a pod
    # from the hub's namespace (the image puller runs on every user node).
    node_selector: str = Field("", validation_alias=_env("NODE_SELECTOR"))

    # --- Metrics ----------------------------------------------------------
    # Serve the derived signals in Prometheus format at /metrics (no user names in it).
    metrics_enabled: bool = Field(True, validation_alias=_env("METRICS_ENABLED"))

    # --- Behaviour --------------------------------------------------------
    # Seconds of inactivity before jupyterhub-idle-culler stops a server (Z2JH cull.timeout).
    # 0 means culling is disabled.
    cull_timeout: int = Field(3600, validation_alias=_env("CULL_TIMEOUT"))
    poll_interval: float = Field(15.0, validation_alias=_env("POLL_INTERVAL"))
    history_hours: float = Field(6.0, validation_alias=_env("HISTORY_HOURS"))
    event_window_minutes: int = Field(120, validation_alias=_env("EVENT_WINDOW_MINUTES"))
    # Fetch the complete user list (for totals and orphaned volumes) every N polls;
    # users with active servers are fetched on every poll.
    full_user_list_every: int = Field(4, validation_alias=_env("FULL_USER_LIST_EVERY"))
    demo: bool = Field(False, validation_alias=_env("DEMO"))

    @field_validator("base_url", "hub_base_url")
    @classmethod
    def _normalize(cls, v: str) -> str:
        return _slashes(v)

    @field_validator("allowed_users", "allowed_groups", mode="before")
    @classmethod
    def _csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @model_validator(mode="after")
    def _derive(self) -> Settings:
        if self.auth is None:
            self.auth = "none" if self.demo else "jupyterhub"
        self.hub_public_prefix = (
            _slashes(self.hub_public_prefix)
            if self.hub_public_prefix
            else f"{self.hub_base_url}hub/"
        )
        self.poll_interval = max(self.poll_interval, 1.0)
        self.full_user_list_every = max(self.full_user_list_every, 1)
        return self

    @property
    def hub_internal_url(self) -> str:
        """Internal hub URL without the trailing /api, e.g. http://hub:8081/hub."""
        url = self.hub_api_url.rstrip("/")
        return url[: -len("/api")] if url.endswith("/api") else url


@lru_cache
def get_settings() -> Settings:
    return Settings()

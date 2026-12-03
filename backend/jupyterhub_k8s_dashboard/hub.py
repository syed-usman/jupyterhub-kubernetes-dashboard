"""Talking to the JupyterHub REST API and parsing the hub's Prometheus metrics."""

from __future__ import annotations

import math
from typing import Any
from urllib.parse import quote

import httpx
from prometheus_client.parser import text_string_to_metric_families

from .models import HubMetrics, SpawnStats

SPAWN_METRIC = "jupyterhub_server_spawn_duration_seconds"


class HubClient:
    """Thin async client for the endpoints the dashboard needs.

    Scopes the service token needs (granted via ``hub.loadRoles`` in Z2JH):
    ``list:users``, ``read:users``, ``read:servers``, ``read:metrics``.
    """

    def __init__(self, api_url: str, base_url: str, token: str, timeout: float = 10.0):
        self.api_url = api_url.rstrip("/")
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            headers={"Authorization": f"token {token}"} if token else {},
            timeout=timeout,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def version(self) -> str | None:
        r = await self._client.get(f"{self.api_url}/")
        r.raise_for_status()
        return r.json().get("version")

    async def users(self, page_size: int = 200, state: str | None = None) -> list[dict[str, Any]]:
        """Users, following JupyterHub's pagination (hub >= 2.0).

        ``state="active"`` returns only users with a running or pending server, which is
        all a poll needs for the server list and is much cheaper on large hubs.
        """
        users: list[dict[str, Any]] = []
        offset = 0
        while True:
            params: dict[str, Any] = {"offset": offset, "limit": page_size}
            if state:
                params["state"] = state
            r = await self._client.get(
                f"{self.api_url}/users",
                params=params,
                headers={"Accept": "application/jupyterhub-pagination+json"},
            )
            r.raise_for_status()
            body = r.json()
            if isinstance(body, list):  # hub without pagination support
                return body
            users.extend(body.get("items", []))
            nxt = (body.get("_pagination") or {}).get("next")
            if not nxt:
                return users
            offset = nxt["offset"]

    async def user(self, name: str) -> dict[str, Any] | None:
        """One user's model, or None if the hub no longer has that user."""
        r = await self._client.get(f"{self.api_url}/users/{quote(name, safe='')}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    async def metrics_text(self) -> str:
        r = await self._client.get(f"{self.base_url}/metrics")
        r.raise_for_status()
        return r.text


def _quantile(q: float, cumulative: list[tuple[float, float]]) -> float | None:
    """histogram_quantile() over cumulative (le, count) buckets, as Prometheus does it."""
    if not cumulative:
        return None
    total = cumulative[-1][1]
    if total <= 0:
        return None
    rank = q * total
    prev_le, prev_count = 0.0, 0.0
    for le, count in cumulative:
        if count >= rank:
            if math.isinf(le):
                return prev_le  # the best we can say: above the highest finite bucket
            if count == prev_count:
                return le
            return prev_le + (le - prev_le) * (rank - prev_count) / (count - prev_count)
        prev_le, prev_count = le, count
    return prev_le


def parse_hub_metrics(text: str) -> HubMetrics:
    out = HubMetrics()
    spawn_buckets: dict[str, dict[float, float]] = {}
    spawn_counts: dict[str, float] = {}

    for family in text_string_to_metric_families(text):
        name = family.name
        for s in family.samples:
            if name == "jupyterhub_total_users":
                out.total_users = int(s.value)
            elif name == "jupyterhub_running_servers":
                out.running_servers = int(s.value)
            elif name == "jupyterhub_active_users":
                out.active_users[s.labels.get("period", "?")] = int(s.value)
            elif name == "jupyterhub_request_duration_seconds" and s.name.endswith("_count"):
                code = s.labels.get("code", "")
                cls = f"{code[:1]}xx" if code[:1].isdigit() else "other"
                out.requests_by_class[cls] = out.requests_by_class.get(cls, 0) + int(s.value)
            elif name == SPAWN_METRIC:
                status = s.labels.get("status", "unknown")
                if s.name.endswith("_bucket"):
                    le = float(s.labels["le"])
                    spawn_buckets.setdefault(status, {})[le] = s.value
                elif s.name.endswith("_count"):
                    spawn_counts[status] = s.value

    if spawn_counts or spawn_buckets:
        ok = sorted(spawn_buckets.get("success", {}).items())
        noncumulative: list[tuple[float, int]] = []
        prev = 0.0
        for le, count in ok:
            noncumulative.append((le, int(count - prev)))
            prev = count
        by_status = {k: int(v) for k, v in spawn_counts.items()}
        out.spawn = SpawnStats(
            buckets=noncumulative,
            success=by_status.get("success", 0),
            failure=sum(v for k, v in by_status.items() if k != "success"),
            p50=_quantile(0.5, ok),
            p95=_quantile(0.95, ok),
            by_status=by_status,
        )
    return out

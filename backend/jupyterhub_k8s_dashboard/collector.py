"""Polls the cluster and the hub on an interval and keeps the latest snapshot plus history."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from .config import Settings
from .hub import HubClient, parse_hub_metrics
from .models import HistoryPoint, HubMetrics, Snapshot, SourceStatus
from .snapshot import build_snapshot, history_point

log = logging.getLogger(__name__)

# Refresh the hub version this often (polls); it only changes on hub upgrades.
HUB_VERSION_EVERY = 40


def _short(e: BaseException) -> str:
    msg = str(e) or type(e).__name__
    return msg if len(msg) < 200 else msg[:197] + "..."


class Collector:
    def __init__(self, settings: Settings):
        self.settings = settings
        maxlen = max(10, int(settings.history_hours * 3600 / settings.poll_interval))
        self.history: deque[HistoryPoint] = deque(maxlen=maxlen)
        self.snapshot: Snapshot | None = None
        self.last_success: float | None = None  # monotonic time of the last good poll
        self.hub: HubClient | None = None
        self._reader = None
        self._hub_version: str | None = None
        self._polls = 0
        # Full user list, refreshed every `full_user_list_every` polls. The previous
        # list is kept too, so a user skipped by offset pagination while another was
        # deleted is not reported as missing for one poll.
        self._all_names: set[str] | None = None
        self._prev_names: set[str] = set()
        self._task: asyncio.Task | None = None
        self._demo = None

    @property
    def poll_timeout(self) -> float:
        """A poll that takes longer than this is abandoned."""
        return max(self.settings.poll_interval * 4, self.settings.k8s_timeout + 15, 60)

    @property
    def stale_after(self) -> float:
        """Seconds without a good poll after which health checks fail."""
        return self.poll_timeout + self.settings.poll_interval * 2

    def is_stale(self) -> bool:
        return self.last_success is None or time.monotonic() - self.last_success > self.stale_after

    async def start(self) -> None:
        if self.settings.demo:
            from .demo import DemoCluster

            self._demo = DemoCluster()
            self.history.extend(self._demo.history(datetime.now(UTC), self.settings))
        else:
            from .k8s import ClusterReader, load_kube_config

            load_kube_config()
            s = self.settings
            self._reader = ClusterReader(
                s.namespace,
                all_namespace_pods=s.all_namespace_pods,
                timeout=s.k8s_timeout,
                node_selector=s.node_selector,
            )
            self.hub = HubClient(s.hub_api_url, s.hub_internal_url, s.hub_api_token)
        try:
            await self.refresh()
        except Exception:  # noqa: BLE001 - keep serving and retry on the next poll
            log.exception("First refresh failed; retrying every %ss", self.settings.poll_interval)
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self.hub:
            await self.hub.aclose()
        if self._reader:
            self._reader.close()

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.settings.poll_interval)
            try:
                await self.refresh()
            except Exception:  # keep polling whatever happens
                log.exception("Refresh failed")

    async def refresh(self) -> Snapshot:
        if self._demo is not None:
            snap = self._demo.snapshot(datetime.now(UTC), self.settings)
        else:
            try:
                snap = await asyncio.wait_for(self._collect(), timeout=self.poll_timeout)
            except TimeoutError:
                raise TimeoutError(f"poll took longer than {self.poll_timeout:.0f}s") from None
        self.snapshot = snap
        self.history.append(history_point(snap))
        self.last_success = time.monotonic()
        return snap

    async def _users(self) -> tuple[list[dict[str, Any]], set[str] | None]:
        """Users with active servers, and (from time to time) every user name."""
        assert self.hub is not None
        full = self._all_names is None or self._polls % self.settings.full_user_list_every == 0
        if full:
            everyone = await self.hub.users()
            names = {u["name"] for u in everyone}
            self._prev_names, self._all_names = self._all_names or names, names
            return everyone, names | self._prev_names
        active = await self.hub.users(state="active")
        return active, (self._all_names or set()) | self._prev_names

    async def _collect(self) -> Snapshot:
        assert self.hub is not None and self._reader is not None
        s = self.settings
        self._polls += 1
        raw, users, metrics = await asyncio.gather(
            asyncio.to_thread(self._reader.fetch),
            self._users(),
            self.hub.metrics_text(),
            return_exceptions=True,
        )
        if isinstance(raw, BaseException):
            raise raw

        sources: dict[str, SourceStatus] = {
            "kubernetes": SourceStatus(ok="pods" not in raw.errors, error=raw.errors.get("pods")),
        }
        partial = {k: v for k, v in raw.errors.items() if k not in ("pods", "metrics-server")}
        if partial:
            sources["kubernetes"] = SourceStatus(
                ok=sources["kubernetes"].ok,
                error="; ".join(f"{k}: {v}" for k, v in partial.items()),
            )
        sources["metrics_server"] = SourceStatus(
            ok="metrics-server" not in raw.errors, error=raw.errors.get("metrics-server")
        )

        hub_users: list[dict[str, Any]] | None = None
        names: set[str] | None = None
        if isinstance(users, BaseException):
            sources["hub_api"] = SourceStatus(ok=False, error=_short(users))
        else:
            hub_users, names = users
            sources["hub_api"] = SourceStatus(ok=True)

        hub_metrics: HubMetrics | None = None
        if isinstance(metrics, BaseException):
            sources["hub_metrics"] = SourceStatus(ok=False, error=_short(metrics))
        else:
            try:
                hub_metrics = parse_hub_metrics(metrics)
                sources["hub_metrics"] = SourceStatus(ok=True)
            except Exception as e:  # noqa: BLE001
                sources["hub_metrics"] = SourceStatus(ok=False, error=_short(e))

        if hub_users is not None and (
            self._hub_version is None or self._polls % HUB_VERSION_EVERY == 0
        ):
            try:
                self._hub_version = await self.hub.version()
            except Exception:  # noqa: BLE001
                log.debug("Could not read hub version", exc_info=True)

        return build_snapshot(
            raw=raw,
            namespace=s.namespace,
            cull_timeout=s.cull_timeout,
            hub_users=hub_users,
            hub_user_names=names,
            hub_version=self._hub_version,
            hub_metrics=hub_metrics,
            sources=sources,
            event_window_minutes=s.event_window_minutes,
        )

"""Polls the cluster and the hub on an interval and keeps the latest snapshot plus history."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import UTC, datetime

from .config import Settings
from .hub import HubClient, parse_hub_metrics
from .models import HistoryPoint, HubMetrics, Snapshot, SourceStatus
from .snapshot import build_snapshot, history_point

log = logging.getLogger(__name__)


def _short(e: Exception) -> str:
    msg = str(e) or type(e).__name__
    return msg if len(msg) < 200 else msg[:197] + "..."


class Collector:
    def __init__(self, settings: Settings):
        self.settings = settings
        maxlen = max(10, int(settings.history_hours * 3600 / max(settings.poll_interval, 1)))
        self.history: deque[HistoryPoint] = deque(maxlen=maxlen)
        self.snapshot: Snapshot | None = None
        self._hub: HubClient | None = None
        self._hub_version: str | None = None
        self._task: asyncio.Task | None = None
        self._demo = None

    async def start(self) -> None:
        if self.settings.demo:
            from .demo import DemoCluster

            self._demo = DemoCluster()
            self.history.extend(self._demo.history(datetime.now(UTC), self.settings))
        else:
            from .k8s import load_kube_config

            load_kube_config()
            self._hub = HubClient(
                self.settings.hub_api_url, self.settings.hub_base_url, self.settings.hub_api_token
            )
        await self.refresh()
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self._hub:
            await self._hub.aclose()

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
            snap = await self._collect()
        self.snapshot = snap
        self.history.append(history_point(snap))
        return snap

    async def _collect(self) -> Snapshot:
        from .k8s import fetch_cluster

        assert self._hub is not None
        s = self.settings
        raw_task = asyncio.to_thread(fetch_cluster, s.namespace)
        users_task = self._hub.users()
        metrics_task = self._hub.metrics_text()
        raw, users, metrics = await asyncio.gather(
            raw_task, users_task, metrics_task, return_exceptions=True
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

        hub_users = None
        if isinstance(users, BaseException):
            sources["hub_api"] = SourceStatus(ok=False, error=_short(users))
        else:
            hub_users = users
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

        if self._hub_version is None and hub_users is not None:
            try:
                self._hub_version = await self._hub.version()
            except Exception:  # noqa: BLE001
                log.debug("Could not read hub version", exc_info=True)

        return build_snapshot(
            raw=raw,
            namespace=s.namespace,
            cull_timeout=s.cull_timeout,
            hub_users=hub_users,
            hub_version=self._hub_version,
            hub_metrics=hub_metrics,
            sources=sources,
            event_window_minutes=s.event_window_minutes,
        )

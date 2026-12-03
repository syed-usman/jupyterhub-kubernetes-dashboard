"""Prometheus exposition of the dashboard's derived signals.

The same gauges as the OpenTelemetry export (:data:`otel.GAUGES`), served at ``/metrics``
for Prometheus or any scraper that speaks its text format. Names get a
``jupyterhub_dashboard_`` prefix so they never clash with the hub's own ``jupyterhub_*``
metrics. No user names appear in any metric.

``/metrics`` sits at the root path, outside the service prefix, so the JupyterHub proxy
never routes browser traffic to it; scrape the pod or Service directly.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime

from prometheus_client import CollectorRegistry, GCCollector, PlatformCollector, ProcessCollector
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector

from .models import Snapshot
from .otel import GAUGES, gauges

PREFIX = "jupyterhub_dashboard_"


def prom_name(name: str, unit: str) -> str:
    """jupyterhub.spawn.duration.p95 (s) -> jupyterhub_dashboard_spawn_duration_p95_seconds"""
    base = PREFIX + name.removeprefix("jupyterhub.").replace(".", "_")
    return base + "_seconds" if unit == "s" and not base.endswith("_seconds") else base


class SnapshotCollector(Collector):
    def __init__(self, snapshot: Callable[[], Snapshot | None]):
        self._snapshot = snapshot

    def collect(self) -> Iterator[GaugeMetricFamily]:
        snap = self._snapshot()
        points = gauges(snap, datetime.now(UTC)) if snap else {}
        for name, (unit, desc) in GAUGES.items():
            series = points.get(name, [])
            labels = sorted({k for _, attrs in series for k in attrs})
            family = GaugeMetricFamily(prom_name(name, unit), desc, labels=labels)
            for value, attrs in series:
                family.add_metric([str(attrs.get(k, "")) for k in labels], float(value))
            yield family


def registry(snapshot: Callable[[], Snapshot | None]) -> CollectorRegistry:
    """A registry with the snapshot gauges plus the usual process and Python metrics."""
    reg = CollectorRegistry(auto_describe=False)
    reg.register(SnapshotCollector(snapshot))
    ProcessCollector(registry=reg)
    PlatformCollector(registry=reg)
    GCCollector(registry=reg)
    return reg

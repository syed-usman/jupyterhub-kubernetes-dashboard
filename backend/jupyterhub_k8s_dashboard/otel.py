"""Optional OpenTelemetry export.

The dashboard computes signals nothing else in a Z2JH deployment emits: servers about to
be culled, user-placeholder headroom, images missing from user nodes, orphaned volumes.
When ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set (and the ``otel`` extra is installed) these
are exported as OTLP metrics, so you can graph and alert on them in whatever backend
your collector feeds (Grafana Alloy, the OpenTelemetry Collector, ...). The FastAPI app
itself is traced too. Standard ``OTEL_*`` environment variables apply.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable
from datetime import timedelta
from typing import TYPE_CHECKING

from .snapshot import user_nodes

if TYPE_CHECKING:
    from fastapi import FastAPI

    from .collector import Collector
    from .models import Snapshot

log = logging.getLogger(__name__)


def enabled() -> bool:
    return bool(
        os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        or os.environ.get("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
    )


def gauges(s: Snapshot) -> dict[str, tuple[str, str, list[tuple[float, dict]]]]:
    """name -> (unit, description, [(value, attributes)]). Pure, so it is testable."""
    now = s.generated_at
    warn_at = timedelta(seconds=s.deployment.cull_timeout * 0.8)
    servers_by_state: dict[str, int] = {"running": 0, "spawning": 0, "stopping": 0}
    for x in s.servers:
        servers_by_state[x.state] += 1
    near_cull = sum(
        1
        for x in s.servers
        if x.state == "running" and x.last_activity and now - x.last_activity >= warn_at
    )
    placeholder = next((c for c in s.components if c.component == "user-placeholder"), None)
    nodes = user_nodes(s.nodes)
    missing = 0
    if s.image_pull:
        missing = sum(
            len(s.image_pull.images) - len(s.image_pull.present.get(n, []))
            for n in s.image_pull.nodes
        )
    out: dict[str, tuple[str, str, list[tuple[float, dict]]]] = {
        "jupyterhub.servers": (
            "{server}",
            "User servers by state",
            [(v, {"state": k}) for k, v in servers_by_state.items()],
        ),
        "jupyterhub.servers.near_cull": (
            "{server}",
            "Running servers idle for >= 80% of the cull timeout",
            [(near_cull, {})],
        ),
        "jupyterhub.volumes.orphaned": (
            "{volume}",
            "User volumes whose user no longer exists",
            [(sum(v.orphaned for v in s.volumes), {})],
        ),
        "jupyterhub.images.missing": (
            "{image}",
            "Pre-pulled images missing, summed over nodes",
            [(missing, {})],
        ),
        "jupyterhub.components.unready": (
            "{pod}",
            "Desired minus ready replicas per component",
            [(c.desired - c.ready, {"component": c.component}) for c in s.components],
        ),
        "jupyterhub.user_nodes.cpu.requested_ratio": (
            "1",
            "CPU requested / allocatable on user nodes",
            [
                ((n.requested.cpu or 0) / n.allocatable.cpu, {"node": n.name})
                for n in nodes
                if n.allocatable.cpu
            ],
        ),
        "jupyterhub.user_nodes.memory.requested_ratio": (
            "1",
            "Memory requested / allocatable on user nodes",
            [
                ((n.requested.memory or 0) / n.allocatable.memory, {"node": n.name})
                for n in nodes
                if n.allocatable.memory
            ],
        ),
    }
    if placeholder:
        out["jupyterhub.placeholders.ready"] = (
            "{pod}",
            "Ready user-placeholder pods (spare room for new users)",
            [(placeholder.ready, {"desired": placeholder.desired})],
        )
    if s.hub_metrics and s.hub_metrics.spawn and s.hub_metrics.spawn.p95 is not None:
        out["jupyterhub.spawn.duration.p95"] = (
            "s",
            "p95 spawn time since hub start",
            [(s.hub_metrics.spawn.p95, {})],
        )
    return out


def _resource(namespace: str):  # noqa: ANN202
    from opentelemetry.sdk.resources import Resource

    return Resource.create(
        {
            "service.name": os.environ.get("OTEL_SERVICE_NAME", "jupyterhub-k8s-dashboard"),
            "k8s.namespace.name": namespace,
        }
    )


def setup_tracing(app: FastAPI, namespace: str) -> None:
    """Call before the app starts: instrumentation adds middleware."""
    if not enabled():
        return
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        log.warning("OTEL_EXPORTER_OTLP_ENDPOINT is set but the 'otel' extra is not installed")
        return
    provider = TracerProvider(resource=_resource(namespace))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz")


def setup_metrics(collector: Collector) -> None:
    """Call after the first snapshot: gauges are registered from what it contains."""
    if not enabled() or collector.snapshot is None:
        return
    try:
        from opentelemetry import metrics
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.metrics import CallbackOptions, Observation
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    except ImportError:
        return

    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(
        MeterProvider(resource=_resource(collector.settings.namespace), metric_readers=[reader])
    )
    meter = metrics.get_meter("jupyterhub_k8s_dashboard")

    def callback(name: str) -> Callable[[CallbackOptions], Iterable[Observation]]:
        def observe(_: CallbackOptions) -> Iterable[Observation]:
            snap = collector.snapshot
            entry = gauges(snap).get(name) if snap else None
            return [Observation(v, attrs) for v, attrs in entry[2]] if entry else []

        return observe

    for name, (unit, desc, _) in gauges(collector.snapshot).items():
        meter.create_observable_gauge(name, callbacks=[callback(name)], unit=unit, description=desc)
    log.info("OpenTelemetry metrics export enabled")

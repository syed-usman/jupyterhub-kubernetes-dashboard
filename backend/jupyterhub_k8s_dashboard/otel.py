"""Optional OpenTelemetry export.

The dashboard derives signals that Z2JH does not expose as metrics on its own: servers
about to be culled, user-placeholder headroom, images missing from user nodes, orphaned
volumes.
When ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set (and the ``otel`` extra is installed) these
are exported as OTLP metrics, so you can graph and alert on them in whatever backend
your collector feeds (Grafana Alloy, the OpenTelemetry Collector, ...). The FastAPI app
itself is traced too. Standard ``OTEL_*`` environment variables apply.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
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


# name -> (unit, description). Every gauge is registered at start-up, whether or not
# the first snapshot has data for it.
GAUGES: dict[str, tuple[str, str]] = {
    "jupyterhub.servers": ("{server}", "User servers by state"),
    "jupyterhub.servers.near_cull": (
        "{server}",
        "Running servers idle for >= 80% of the cull timeout",
    ),
    "jupyterhub.volumes.orphaned": ("{volume}", "User volumes whose user no longer exists"),
    "jupyterhub.images.missing": ("{image}", "Pre-pulled images missing, summed over nodes"),
    "jupyterhub.components.unready": ("{pod}", "Desired minus ready replicas per component"),
    "jupyterhub.user_nodes.cpu.requested_ratio": ("1", "CPU requested / allocatable on user nodes"),
    "jupyterhub.user_nodes.memory.requested_ratio": (
        "1",
        "Memory requested / allocatable on user nodes",
    ),
    "jupyterhub.placeholders.ready": (
        "{pod}",
        "Ready user-placeholder pods (spare room for new users)",
    ),
    "jupyterhub.placeholders.desired": ("{pod}", "Desired user-placeholder pods"),
    "jupyterhub.spawn.duration.p95": ("s", "p95 spawn time since hub start"),
    "jupyterhub.user_nodes.gpu.requested": ("{gpu}", "GPUs requested on user nodes"),
    "jupyterhub.user_nodes.gpu.allocatable": ("{gpu}", "GPUs allocatable on user nodes"),
    "jupyterhub.servers.gpu_idle": (
        "{server}",
        "Running servers holding GPUs and idle for at least 30 minutes",
    ),
    "jupyterhub.source.up": ("1", "1 if the data source answered on the last poll"),
    "jupyterhub.snapshot.age": ("s", "Seconds since the last successful poll"),
}

# A server holding a GPU and idle this long is reported as wasting it.
GPU_IDLE = timedelta(minutes=30)


def gauges(s: Snapshot, now: datetime | None = None) -> dict[str, list[tuple[float, dict]]]:
    """name -> [(value, attributes)]. Pure, so it is testable. Missing data -> no points.

    ``now`` is the export time (for the snapshot age); it defaults to the snapshot's own.
    """
    exported = now or s.generated_at
    now = s.generated_at
    servers_by_state: dict[str, int] = {"running": 0, "spawning": 0, "stopping": 0, "orphaned": 0}
    for x in s.servers:
        servers_by_state[x.state] = servers_by_state.get(x.state, 0) + 1
    near_cull: list[tuple[float, dict]] = []
    if s.deployment.cull_timeout > 0:
        warn_at = timedelta(seconds=s.deployment.cull_timeout * 0.8)
        near_cull = [
            (
                sum(
                    1
                    for x in s.servers
                    if x.state == "running" and x.last_activity and now - x.last_activity >= warn_at
                ),
                {},
            )
        ]
    placeholder = next((c for c in s.components if c.component == "user-placeholder"), None)
    nodes = user_nodes(s.nodes)
    missing = 0
    if s.image_pull:
        missing = sum(
            len(s.image_pull.images) - len(s.image_pull.present.get(n, []))
            for n in s.image_pull.nodes
        )
    spawn = s.hub_metrics.spawn if s.hub_metrics else None
    gpu_nodes = [n for n in nodes if n.allocatable.gpu]
    gpu_idle = sum(
        1
        for x in s.servers
        if x.state == "running"
        and x.pod
        and (x.pod.requests.gpu or 0) > 0
        and x.last_activity
        and now - x.last_activity >= GPU_IDLE
    )
    return {
        "jupyterhub.servers": [(v, {"state": k}) for k, v in servers_by_state.items()],
        "jupyterhub.servers.near_cull": near_cull,
        "jupyterhub.volumes.orphaned": [(sum(v.orphaned for v in s.volumes), {})],
        "jupyterhub.images.missing": [(missing, {})],
        "jupyterhub.components.unready": [
            (c.desired - c.ready, {"component": c.component}) for c in s.components
        ],
        "jupyterhub.user_nodes.cpu.requested_ratio": [
            ((n.requested.cpu or 0) / n.allocatable.cpu, {"node": n.name})
            for n in nodes
            if n.allocatable.cpu
        ],
        "jupyterhub.user_nodes.memory.requested_ratio": [
            ((n.requested.memory or 0) / n.allocatable.memory, {"node": n.name})
            for n in nodes
            if n.allocatable.memory
        ],
        "jupyterhub.placeholders.ready": [(placeholder.ready, {})] if placeholder else [],
        "jupyterhub.placeholders.desired": [(placeholder.desired, {})] if placeholder else [],
        "jupyterhub.spawn.duration.p95": (
            [(spawn.p95, {})] if spawn and spawn.p95 is not None else []
        ),
        "jupyterhub.user_nodes.gpu.requested": [
            (n.requested.gpu or 0, {"node": n.name}) for n in gpu_nodes
        ],
        "jupyterhub.user_nodes.gpu.allocatable": [
            (n.allocatable.gpu or 0, {"node": n.name}) for n in gpu_nodes
        ],
        "jupyterhub.servers.gpu_idle": [(gpu_idle, {})] if gpu_nodes else [],
        "jupyterhub.source.up": [
            (1 if st.ok else 0, {"source": name}) for name, st in s.sources.items()
        ],
        "jupyterhub.snapshot.age": [(max((exported - now).total_seconds(), 0.0), {})],
    }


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
    """Register every gauge; each reads the collector's latest snapshot when exported."""
    if not enabled():
        return
    try:
        from opentelemetry import metrics
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.metrics import CallbackOptions, Observation
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    except ImportError:
        log.warning("OTEL_EXPORTER_OTLP_ENDPOINT is set but the 'otel' extra is not installed")
        return

    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(
        MeterProvider(resource=_resource(collector.settings.namespace), metric_readers=[reader])
    )
    meter = metrics.get_meter("jupyterhub_k8s_dashboard")

    def callback(name: str) -> Callable[[CallbackOptions], Iterable[Observation]]:
        def observe(_: CallbackOptions) -> Iterable[Observation]:
            snap = collector.snapshot
            points = gauges(snap, datetime.now(UTC)).get(name, []) if snap else []
            return [Observation(v, attrs) for v, attrs in points]

        return observe

    for name, (unit, desc) in GAUGES.items():
        meter.create_observable_gauge(name, callbacks=[callback(name)], unit=unit, description=desc)
    log.info("OpenTelemetry metrics export enabled")

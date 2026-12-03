"""The snapshot the API serves. One document describes the whole deployment at a moment."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "warning", "critical", "unknown"]


class SourceStatus(BaseModel):
    ok: bool
    error: str | None = None


class Resources(BaseModel):
    cpu: float | None = None  # cores
    memory: float | None = None  # bytes
    gpu: float | None = None  # devices (nvidia.com/gpu, MIG slices, amd.com/gpu, ...)


class PodInfo(BaseModel):
    name: str
    phase: str
    ready: bool
    restarts: int = 0
    node: str | None = None
    created: datetime | None = None
    image: str | None = None
    reason: str | None = None  # waiting/terminated reason when not healthy
    requests: Resources = Field(default_factory=Resources)
    limits: Resources = Field(default_factory=Resources)
    usage: Resources | None = None


class VolumeInfo(BaseModel):
    name: str
    user: str | None = None
    phase: str
    capacity: float | None = None  # bytes
    storage_class: str | None = None
    created: datetime | None = None
    orphaned: bool = False  # the hub no longer knows this user
    in_use: bool = False


class ServerInfo(BaseModel):
    user: str
    server_name: str = ""
    admin: bool = False
    groups: list[str] = Field(default_factory=list)
    # orphaned: a user pod the hub has no server for (failed stop, hub lost its state)
    state: Literal["running", "spawning", "stopping", "orphaned"]
    started: datetime | None = None
    last_activity: datetime | None = None
    profile: str | None = None
    pod: PodInfo | None = None
    volume: str | None = None


class ComponentInfo(BaseModel):
    component: str  # the Z2JH `component` label, e.g. hub, proxy, user-scheduler
    kind: str  # Deployment / DaemonSet / StatefulSet / Pods
    name: str
    desired: int
    ready: int
    restarts: int
    images: list[str]
    status: Status
    pods: list[PodInfo]


class NodeInfo(BaseModel):
    name: str
    pool: str | None = None
    purpose: Literal["core", "user", "any"] = "any"
    instance_type: str | None = None
    zone: str | None = None
    ready: bool
    schedulable: bool
    kubelet_version: str | None = None
    created: datetime | None = None
    allocatable: Resources
    requested: Resources
    usage: Resources | None = None
    pods_allocatable: int = 0
    pods_total: int = 0
    user_pods: int = 0
    placeholder_pods: int = 0
    images: list[str] = Field(default_factory=list)


class ImagePullStatus(BaseModel):
    """Which images the continuous image puller pre-pulls, and where they are present."""

    images: list[str]
    nodes: list[str]
    present: dict[str, list[str]]  # node -> required images present on it
    puller_desired: int = 0
    puller_ready: int = 0


class SpawnStats(BaseModel):
    """From the hub's jupyterhub_server_spawn_duration_seconds histogram (since hub start)."""

    # (upper bound seconds, non-cumulative count) for successes. The last bound is +Inf,
    # which JSON serialises as null; the frontend types it as `number | null`.
    buckets: list[tuple[float, int]]
    success: int = 0
    failure: int = 0
    p50: float | None = None
    p95: float | None = None
    by_status: dict[str, int] = Field(default_factory=dict)


class HubMetrics(BaseModel):
    total_users: int | None = None
    running_servers: int | None = None
    active_users: dict[str, int] = Field(default_factory=dict)  # period -> count
    requests_by_class: dict[str, int] = Field(default_factory=dict)  # 2xx/3xx/4xx/5xx
    spawn: SpawnStats | None = None


class EventInfo(BaseModel):
    time: datetime | None
    type: str
    reason: str
    object: str
    message: str
    count: int = 1


class Deployment(BaseModel):
    namespace: str
    release: str | None = None
    chart_version: str | None = None
    hub_version: str | None = None
    kubernetes_version: str | None = None
    cull_timeout: int


class Snapshot(BaseModel):
    generated_at: datetime
    demo: bool = False
    deployment: Deployment
    sources: dict[str, SourceStatus]
    total_users: int | None = None
    servers: list[ServerInfo]
    components: list[ComponentInfo]
    nodes: list[NodeInfo]
    image_pull: ImagePullStatus | None = None
    volumes: list[VolumeInfo]
    hub_metrics: HubMetrics | None = None
    events: list[EventInfo]


class HistoryPoint(BaseModel):
    t: datetime
    running: int
    spawning: int
    active: int  # servers with activity in the last 5 minutes
    cpu_used: float | None = None
    cpu_requested: float = 0
    cpu_allocatable: float = 0
    mem_used: float | None = None
    mem_requested: float = 0
    mem_allocatable: float = 0
    gpu_requested: float = 0
    gpu_allocatable: float = 0

// Thresholds the page uses to decide what is worth flagging. Kept together so they are
// easy to find and tune.

export const GiB = 1024 ** 3;
export const MiB = 1024 ** 2;

/** Never poll faster than this, whatever the server suggests. */
export const MIN_POLL_SECONDS = 5;
/** Show the "data is stale" badge when the last good snapshot is older than this. */
export const STALE_AFTER_MS = 60_000;

/** A server used in the last N seconds counts as active (matches the backend). */
export const ACTIVE_WINDOW_S = 300;
/** A server still spawning after this long is reported as slow. */
export const SLOW_SPAWN_S = 180;
/** Warn when a server has been idle for this fraction of the cull timeout. */
export const NEAR_CULL_FRACTION = 0.8;

/** Meter colours: warning and critical fill levels. */
export const METER_WARNING = 0.85;
export const METER_CRITICAL = 0.95;
/** Warn when user nodes have more than this fraction of memory requested. */
export const USER_MEMORY_WARNING = 0.9;
/** Warn when more than this fraction of spawns failed (after MIN_SPAWNS_FOR_RATE spawns). */
export const SPAWN_FAILURE_WARNING = 0.05;
export const MIN_SPAWNS_FOR_RATE = 20;

/** Points shown in KPI sparklines. */
export const SPARKLINE_POINTS = 60;
/** How many broken servers to list individually in "Needs attention". */
export const MAX_LISTED_BROKEN = 4;

/** A server holding a GPU and idle this long is reported as wasting it (seconds). */
export const GPU_IDLE_S = 30 * 60;

export const SOURCE_LABELS: Record<string, string> = {
  kubernetes: "Kubernetes",
  hub_api: "Hub API",
  hub_metrics: "Hub metrics",
  metrics_server: "metrics-server",
};

export const SOURCE_NAMES: Record<string, string> = {
  kubernetes: "Kubernetes API",
  hub_api: "JupyterHub API",
  hub_metrics: "JupyterHub metrics",
  metrics_server: "metrics-server",
};

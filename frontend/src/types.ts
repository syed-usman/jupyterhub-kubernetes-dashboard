// Mirrors backend/jupyterhub_k8s_dashboard/models.py

export type Status = "ok" | "warning" | "critical" | "unknown";

export interface Resources {
  cpu: number | null;
  memory: number | null;
  gpu?: number | null; // devices: nvidia.com/gpu, MIG slices, amd.com/gpu, ...
}

export interface PodInfo {
  name: string;
  phase: string;
  ready: boolean;
  restarts: number;
  node: string | null;
  created: string | null;
  image: string | null;
  reason: string | null;
  requests: Resources;
  limits: Resources;
  usage: Resources | null;
}

export interface ServerInfo {
  user: string;
  server_name: string;
  admin: boolean;
  groups: string[];
  /** orphaned: a user pod the hub has no server for (it still uses node capacity) */
  state: "running" | "spawning" | "stopping" | "orphaned";
  started: string | null;
  last_activity: string | null;
  profile: string | null;
  pod: PodInfo | null;
  volume: string | null;
}

export interface ComponentInfo {
  component: string;
  kind: string;
  name: string;
  desired: number;
  ready: number;
  restarts: number;
  images: string[];
  status: Status;
  pods: PodInfo[];
}

export interface NodeInfo {
  name: string;
  pool: string | null;
  purpose: "core" | "user" | "any";
  instance_type: string | null;
  zone: string | null;
  ready: boolean;
  schedulable: boolean;
  kubelet_version: string | null;
  created: string | null;
  allocatable: Resources;
  requested: Resources;
  usage: Resources | null;
  pods_allocatable: number;
  pods_total: number;
  user_pods: number;
  placeholder_pods: number;
  images: string[];
}

export interface ImagePullStatus {
  images: string[];
  nodes: string[];
  present: Record<string, string[]>;
  puller_desired: number;
  puller_ready: number;
}

export interface VolumeInfo {
  name: string;
  user: string | null;
  phase: string;
  capacity: number | null;
  storage_class: string | null;
  created: string | null;
  orphaned: boolean;
  in_use: boolean;
}

export interface SpawnStats {
  buckets: [number | null, number][]; // null upper bound = +Inf
  success: number;
  failure: number;
  p50: number | null;
  p95: number | null;
  by_status: Record<string, number>;
}

export interface HubMetrics {
  total_users: number | null;
  running_servers: number | null;
  active_users: Record<string, number>;
  requests_by_class: Record<string, number>;
  spawn: SpawnStats | null;
}

export interface EventInfo {
  time: string | null;
  type: string;
  reason: string;
  object: string;
  message: string;
  count: number;
}

export interface Snapshot {
  generated_at: string;
  demo: boolean;
  deployment: {
    namespace: string;
    release: string | null;
    chart_version: string | null;
    hub_version: string | null;
    kubernetes_version: string | null;
    cull_timeout: number;
  };
  sources: Record<string, { ok: boolean; error: string | null }>;
  total_users: number | null;
  servers: ServerInfo[];
  components: ComponentInfo[];
  nodes: NodeInfo[];
  image_pull: ImagePullStatus | null;
  volumes: VolumeInfo[];
  hub_metrics: HubMetrics | null;
  events: EventInfo[];
}

export interface HistoryPoint {
  t: string;
  running: number;
  spawning: number;
  active: number;
  cpu_used: number | null;
  cpu_requested: number;
  cpu_allocatable: number;
  mem_used: number | null;
  mem_requested: number;
  mem_allocatable: number;
  gpu_requested?: number;
  gpu_allocatable?: number;
}

export interface Me {
  name: string | null;
  auth: string;
  admin?: boolean;
  groups?: string[];
  hub_url?: string;
  poll_interval?: number;
  version?: string;
}

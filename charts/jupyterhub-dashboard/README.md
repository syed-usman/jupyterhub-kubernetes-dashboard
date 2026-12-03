# jupyterhub-dashboard Helm chart

A read-only operations dashboard for [Zero to JupyterHub](https://z2jh.jupyter.org) deployments. See the [project README](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard) for screenshots and the full story.

## Requirements

- A Zero to JupyterHub release (chart 4.x is tested; 3.x should work) running JupyterHub 2.0 or newer.
- Helm 3.8 or newer (OCI charts).
- Permission to create a ClusterRole and ClusterRoleBinding, unless you set `rbac.clusterWide=false`.
- Optional: [metrics-server](https://github.com/kubernetes-sigs/metrics-server) for live CPU and memory usage.

## Install

Install into **the same namespace as your hub**, after registering the service in your Z2JH config (see [`examples/z2jh-config.yaml`](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/blob/main/examples/z2jh-config.yaml)):

```sh
helm install jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard \
  --namespace <hub-namespace> --version <version>
```

Upgrade with `helm upgrade` and the same arguments. To remove it, run `helm uninstall jupyterhub-dashboard -n <hub-namespace>` and delete the `dashboard` entries under `hub.services` and `hub.loadRoles` in your Z2JH config.

## Values

### JupyterHub connection

| Key | Default | Description |
|---|---|---|
| `hub.serviceName` | `dashboard` | The key under `hub.services` in your Z2JH config. The dashboard is served at `/services/<serviceName>/` and logs users in as that service. |
| `hub.apiUrl` | `http://hub:8081/hub/api` | The hub API inside the cluster. Change it if the hub uses a `fullnameOverride` or lives in another namespace. |
| `hub.tokenSecret.name` | `hub` | Secret that holds the service's API token. Z2JH creates it. |
| `hub.tokenSecret.key` | `hub.services.<serviceName>.apiToken` | Key inside that Secret. The default is where Z2JH puts generated service tokens. |

### Access

| Key | Default | Description |
|---|---|---|
| `auth` | `jupyterhub` | `jupyterhub`: log in through JupyterHub OAuth; users need `access:services!service=<serviceName>` (admins have it). `none`: no login at all, only for `kubectl port-forward` on a dev cluster. |
| `allowedUsers` | `[]` | If set, only these JupyterHub users may log in, on top of the hub's service permission. |
| `allowedGroups` | `[]` | If set, only members of these JupyterHub groups may log in. |

`allowedUsers` and `allowedGroups` are checked at login. Sessions last 12 hours, so removing someone takes effect at their next login at the latest.

### Behaviour

| Key | Default | Description |
|---|---|---|
| `cullTimeout` | `3600` | Your Z2JH `cull.timeout` in seconds. Drives the idle bars and the "will be culled soon" warning. |
| `pollInterval` | `15` | Seconds between polls of the hub and Kubernetes APIs. |
| `historyHours` | `6` | Hours of time-series history kept in memory. Lost on restart. |
| `otel.endpoint` | `""` | OTLP/HTTP endpoint (for example `http://alloy.monitoring:4318`). Empty disables export. |
| `otel.serviceName` | `jupyterhub-k8s-dashboard` | `service.name` on exported metrics and traces. |
| `extraEnv` | `[]` | Extra environment variables, as a list of `{name, value}` or `valueFrom` entries. See [Environment variables](#environment-variables). |

### Kubernetes objects

| Key | Default | Description |
|---|---|---|
| `image.repository` | `ghcr.io/syed-usman/jupyterhub-kubernetes-dashboard` | Image (linux/amd64 and linux/arm64). |
| `image.tag` | chart `appVersion` | Image tag. |
| `image.pullPolicy` | `IfNotPresent` | |
| `fullnameOverride` | `jupyterhub-dashboard` | Name of all objects. **The Service name must match the `url` in your Z2JH `hub.services` entry**, so change both together. |
| `service.port` | `8000` | Service port; also part of the `url` in your Z2JH config. |
| `rbac.create` | `true` | Create the Role, ClusterRole and their bindings. The ServiceAccount is always created. |
| `rbac.clusterWide` | `true` | Also read nodes, pods in all namespaces (to compute each node's requested CPU and memory) and node metrics. With `false`, node panels stay empty and everything namespaced still works. |
| `networkPolicy.enabled` | `true` | Allow ingress only from the Z2JH `proxy` and `autohttps` pods. |
| `networkPolicy.extraIngress` | `[]` | Extra `ingress` rules appended to the policy, for example for a Prometheus scraper or an ingress controller. |
| `resources` | requests `20m` CPU / `96Mi`, limit `384Mi` | Container resources. Memory grows with the number of users and `historyHours`. |
| `podSecurityContext` | non-root (65534), `RuntimeDefault` seccomp | |
| `securityContext` | read-only root FS, no privilege escalation, all capabilities dropped | |
| `nodeSelector`, `tolerations` | `{}`, `[]` | |
| `affinity` | prefer `hub.jupyter.org/node-purpose: core` | Runs next to the hub on core nodes when they are labelled. |
| `podAnnotations` | `{}` | |

### Environment variables

Settings without a chart value can be set through `extraEnv`:

| Variable | Default | Description |
|---|---|---|
| `EVENT_WINDOW_MINUTES` | `120` | How far back the events panel looks. |
| `JUPYTERHUB_BASE_URL_HUB` | `/hub/` | The hub's public path. Set it if your hub runs under a non-root `hub.baseUrl`, for example `/jupyter/hub/`. |
| `LOG_LEVEL` | `INFO` | Python log level. |
| `OTEL_*` | | Standard OpenTelemetry SDK variables, for example `OTEL_EXPORTER_OTLP_HEADERS` for authentication. |

## Permissions

| Scope | Resources | Verbs | Why |
|---|---|---|---|
| Hub namespace | pods, persistentvolumeclaims, events | get, list | user servers, volumes, events |
| Hub namespace | deployments, daemonsets, statefulsets | get, list | the chart's components and the image pullers |
| Hub namespace | `metrics.k8s.io` pods | get, list | live usage per user server |
| Cluster (`rbac.clusterWide`) | nodes, pods | get, list | node capacity, and requests from every pod on a node |
| Cluster (`rbac.clusterWide`) | `metrics.k8s.io` nodes | get, list | live usage per node |

The dashboard never reads Secrets. Kubernetes injects the hub token into the container as the `JUPYTERHUB_API_TOKEN` environment variable from `hub.tokenSecret`. The hub token itself should carry only `list:users`, `read:users`, `read:servers` and `read:metrics`.

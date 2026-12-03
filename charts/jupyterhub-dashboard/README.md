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

The chart ships a `values.schema.json`: unknown keys and wrong types fail `helm install` and `helm template` instead of being silently ignored.

### JupyterHub connection

| Key | Default | Description |
|---|---|---|
| `hub.serviceName` | `dashboard` | The key under `hub.services` in your Z2JH config. The dashboard is served at `<baseUrl>services/<serviceName>/` and logs users in as that service. |
| `hub.baseUrl` | `/` | Your Z2JH `hub.baseUrl`, for hubs served under a path such as `/jupyter/`. |
| `hub.apiUrl` | `http://hub:8081/hub/api` | The hub API inside the cluster. Change it if the hub uses a `fullnameOverride` or lives in another namespace. |
| `hub.tokenSecret.name` | `hub` | Secret that holds the service's API token. Z2JH creates it. |
| `hub.tokenSecret.key` | `hub.services.<serviceName>.apiToken` | Key inside that Secret. The default is where Z2JH puts generated service tokens. |

### Access

| Key | Default | Description |
|---|---|---|
| `auth` | `jupyterhub` | `jupyterhub`: log in through JupyterHub OAuth; users need `access:services!service=<serviceName>` (admins have it). `none`: **no login at all**; anyone who can reach the service through the hub sees every user's data. Only for a local dev cluster. |
| `adminOnly` | `false` | Only hub admins may open the dashboard, whatever roles grant otherwise. |
| `allowedUsers` | `[]` | If set, only these JupyterHub users may log in, on top of the hub's service permission. |
| `allowedGroups` | `[]` | If set, only members of these JupyterHub groups may log in. |
| `cookieSecret.existingSecret` | `""` | Secret holding the session-signing key. Empty: the chart generates one and keeps it across upgrades. Set this with Argo CD, Flux or other tools that render without cluster access. |
| `cookieSecret.key` | `cookie-secret` | Key inside that Secret. |

`adminOnly`, `allowedUsers` and `allowedGroups` are enforced on every request. Each viewer is re-checked against the hub every 5 minutes (deleted users, lost admin rights and group changes take effect then), and sessions last one hour, after which the browser silently logs in again.

### Behaviour

| Key | Default | Description |
|---|---|---|
| `cullTimeout` | `3600` | Your Z2JH `cull.timeout` in seconds. Drives the idle bars and the "will be culled soon" warning. `0` means culling is off. |
| `pollInterval` | `15` | Seconds between polls of the hub and Kubernetes APIs. |
| `historyHours` | `6` | Hours of time-series history kept in memory. Lost on restart. |
| `eventWindowMinutes` | `120` | How far back the events panel looks. |
| `logLevel` | `INFO` | Python log level. |
| `otel.endpoint` | `""` | OTLP/HTTP endpoint (for example `http://alloy.monitoring:4318`). Empty disables export. |
| `otel.serviceName` | `jupyterhub-k8s-dashboard` | `service.name` on exported metrics and traces. |
| `nodes.selector` | `""` | Label selector for the nodes to show. Empty: nodes labelled `hub.jupyter.org/node-purpose`, plus any node running a pod from the hub's namespace. Set it on a shared cluster with unlabelled pools, for example `cloud.google.com/gke-nodepool in (jupyter-core,jupyter-user)`. |
| `extraEnv` | `[]` | Extra environment variables, as a list of `{name, value}` or `valueFrom` entries. See [Environment variables](#environment-variables). |

### Metrics

| Key | Default | Description |
|---|---|---|
| `metrics.enabled` | `true` | Serve Prometheus metrics at `/metrics` on the pod (no user names in them). |
| `metrics.serviceMonitor.enabled` | `false` | Create a prometheus-operator `ServiceMonitor`. |
| `metrics.serviceMonitor.interval`, `.scrapeTimeout` | `30s`, `10s` | |
| `metrics.serviceMonitor.labels` | `{}` | Labels your Prometheus selects ServiceMonitors by, e.g. `{release: kube-prometheus-stack}`. |
| `metrics.prometheusRule.enabled` | `false` | Create a `PrometheusRule` with the alerts listed in the [main README](../../README.md#alerts). |
| `metrics.prometheusRule.labels` | `{}` | Labels on the PrometheusRule object. |
| `metrics.prometheusRule.alertLabels` | `{}` | Labels added to every alert, for routing. |
| `metrics.prometheusRule.extraRules` | `[]` | More rules in PrometheusRule format. |
| `metrics.scrapeAnnotations` | `false` | Add `prometheus.io/scrape` annotations to the pod. |
| `metrics.allowFrom` | `[]` | NetworkPolicy `from` peers allowed to reach `/metrics`, e.g. `[{namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}}]`. |

### Kubernetes objects

| Key | Default | Description |
|---|---|---|
| `image.repository` | `ghcr.io/syed-usman/jupyterhub-kubernetes-dashboard` | Image (linux/amd64 and linux/arm64). |
| `image.tag` | chart `appVersion` | Image tag. |
| `image.digest` | `""` | Pin the image by digest (`sha256:...`); overrides `image.tag`. |
| `image.pullPolicy` | `IfNotPresent` | |
| `imagePullSecrets` | `[]` | For a private mirror of the image. |
| `fullnameOverride` | `jupyterhub-dashboard` | Name of all objects. **The Service name must match the `url` in your Z2JH `hub.services` entry**, so change both together. |
| `service.port` | `8000` | Service port; also part of the `url` in your Z2JH config. |
| `serviceAccount.annotations` | `{}` | Annotations on the ServiceAccount (always created). |
| `rbac.create` | `true` | Create the Role, ClusterRole and their bindings. |
| `rbac.clusterWide` | `true` | A ClusterRole to list nodes and node metrics. With `false`, node panels stay empty and everything namespaced still works. |
| `rbac.allNamespacePods` | `true` | Also list pods in all namespaces, to compute how much of each node is requested. The dashboard keeps only each pod's node, phase and requests, but the permission lets its ServiceAccount read full pod specs cluster-wide. With `false`, node requests count only the hub's namespace. |
| `networkPolicy.enabled` | `true` | Allow ingress only from the Z2JH proxy pods (`app: jupyterhub`, `component: proxy`). |
| `networkPolicy.extraIngress` | `[]` | Extra `ingress` rules appended to the policy, for example for an ingress controller. For Prometheus, `metrics.allowFrom` is simpler. |
| `resources` | requests `20m` CPU / `96Mi`, limit `384Mi` | Container resources. Memory grows with the number of users and `historyHours`. |
| `podSecurityContext` | non-root (65534), `RuntimeDefault` seccomp | |
| `securityContext` | read-only root FS, no privilege escalation, all capabilities dropped | |
| `nodeSelector`, `tolerations` | `{}`, `[]` | |
| `affinity` | prefer `hub.jupyter.org/node-purpose: core` | Runs next to the hub on core nodes when they are labelled. |
| `podAnnotations`, `podLabels` | `{}` | |

### Environment variables

Settings without a chart value can be set through `extraEnv`:

| Variable | Default | Description |
|---|---|---|
| `DASHBOARD_SESSION_MAX_AGE` | `3600` | Session length in seconds. |
| `DASHBOARD_SESSION_RECHECK` | `300` | How often (seconds) a logged-in user is re-checked against the hub. |
| `DASHBOARD_COOKIE_SECURE` | `auto` | `auto` marks cookies `Secure` when the request came over HTTPS (`X-Forwarded-Proto`); `true` or `false` to force. |
| `FORWARDED_ALLOW_IPS` | `*` | Proxies whose `X-Forwarded-*` headers are trusted. The NetworkPolicy already limits callers to the hub's proxy. |
| `JUPYTERHUB_BASE_URL_HUB` | `<hub.baseUrl>hub/` | The hub's public path, if it differs from the usual layout. |
| `K8S_REQUEST_TIMEOUT` | `30` | Seconds to wait for one Kubernetes API response. A poll that takes much longer is abandoned and `/healthz` fails until data is fresh again. |
| `FULL_USER_LIST_EVERY` | `4` | Fetch every hub user (for totals and orphaned volumes) every N polls; users with active servers are fetched every poll. |
| `METRICS_ENABLED`, `NODE_SELECTOR` | `true`, `""` | Set by `metrics.enabled` and `nodes.selector`. |
| `OTEL_*` | | Standard OpenTelemetry SDK variables, for example `OTEL_EXPORTER_OTLP_HEADERS` for authentication. |

## Permissions

| Scope | Resources | Verbs | Why |
|---|---|---|---|
| Hub namespace | pods, persistentvolumeclaims, events | list | user servers, volumes, events |
| Hub namespace | deployments, daemonsets, statefulsets | list | the chart's components and the image pullers |
| Hub namespace | `metrics.k8s.io` pods | list | live usage per user server |
| Cluster (`rbac.clusterWide`) | nodes | list | node capacity and images |
| Cluster (`rbac.clusterWide`) | `metrics.k8s.io` nodes | list | live usage per node |
| Cluster (`rbac.allNamespacePods`) | pods | list | requests from every pod on a node; only node, phase and requests are kept |

`list` is the only verb. The dashboard never reads Secrets. Kubernetes injects the hub token into the container as the `JUPYTERHUB_API_TOKEN` environment variable from `hub.tokenSecret`. The hub token itself should carry only `list:users`, `read:users`, `read:servers` and `read:metrics`.

# JupyterHub Kubernetes Dashboard

**An operations dashboard for [Zero to JupyterHub](https://z2jh.jupyter.org) deployments.** It shows who is running what, what each server costs your nodes, what the chart's own components are doing, and what needs your attention, on one page you open from the hub's own **Services** menu.

[![CI](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-open-41c7e0)](https://syed-usman.github.io/jupyterhub-kubernetes-dashboard/)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)
[![Buy me a coffee](https://img.shields.io/badge/Buy%20me%20a%20coffee-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/syedusman)

**[→ Open the live demo](https://syed-usman.github.io/jupyterhub-kubernetes-dashboard/)** (a simulated cluster, no install needed)

![The dashboard on a busy teaching morning](docs/images/dashboard-dark.png)

It installs next to your existing hub with **ten lines of Z2JH config and one `helm install`**. There are no tokens to create and no extra database. It is read-only by design.

---

## What you get

**What needs attention, sorted by severity.** Components that are not ready, servers stuck spawning or crash-looping, user pods the hub has lost track of, nodes that are cordoned or not ready, images the pre-puller has not pulled yet, low headroom, every GPU taken or held by idle servers, servers about to be culled, and volumes that belong to deleted users.

![Needs attention](docs/images/attention.png)

**Every user server**, with what it uses against its limits, which node and profile it runs on, and an idle bar that fills toward your `cull.timeout`.

![User servers](docs/images/servers.png)

**Nodes the way Z2JH sees them.** Core and user pools (from `hub.jupyter.org/node-purpose`), requested CPU and memory against allocatable with live usage marked on each bar, user servers and placeholder pods per node.

![Nodes](docs/images/nodes.png)

**The chart's own components:** hub, proxy, autohttps, user-scheduler, the image pullers and the user placeholders, plus a **spawn-time histogram** from the hub's own metrics.

![Components and spawn time](docs/images/components-spawns.png)

**GPUs, if you have them.** GPU requests and capacity per node and per server (`nvidia.com/gpu`, MIG slices, AMD and Intel GPUs), with a warning when every GPU is taken and a list of idle servers holding one.

**Prometheus metrics and alerts.** The same signals at `/metrics`, with an optional ServiceMonitor and a PrometheusRule of ready-made alerts, so the page you check also becomes something that pages you. See [Metrics and alerts](#metrics-and-alerts).

Also on the page: running and active servers over time, user-node capacity over time, which pre-pulled images are present on which node, every user volume with orphans flagged, and recent namespace events. There is a light theme too.

<details>
<summary>Full page, light theme</summary>

![Light theme](docs/images/dashboard-light.png)
![Full page](docs/images/full-page.png)

</details>

---

## Install

### Requirements

| | |
|---|---|
| Zero to JupyterHub | chart 4.x (tested with 4.4.5); 3.x should work but is not tested in CI |
| JupyterHub | 2.0 or newer (RBAC scopes, paginated API) |
| Helm | 3.8 or newer (OCI charts) |
| Kubernetes | any version Z2JH supports; images for linux/amd64 and linux/arm64 |
| Permissions | create a ClusterRole and ClusterRoleBinding, or set `rbac.clusterWide=false` |
| metrics-server | optional, for live CPU and memory |
| Prometheus | optional; prometheus-operator CRDs for the ServiceMonitor and PrometheusRule |

Both steps use the namespace your hub runs in. Replace `jhub` below with your release name and namespace.

### 1. Register the dashboard with your hub

Add this to your Z2JH `config.yaml`:

```yaml
hub:
  services:
    dashboard:
      url: http://jupyterhub-dashboard:8000
      display: true            # adds it to the hub's Services menu
      oauth_no_confirm: true   # skip the "authorize this service?" page
  loadRoles:
    dashboard:
      services: [dashboard]
      scopes: [list:users, read:users, read:servers, read:metrics]
```

then upgrade your hub as usual:

```sh
helm upgrade --install jhub jupyterhub/jupyterhub -n jhub --values config.yaml
```

Z2JH generates the service's API token for you and keeps it in its `hub` Secret, so there is nothing to copy.

### 2. Install the dashboard

```sh
helm install jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard \
  --version 0.2.0 -n jhub
```

Pin `--version` so upgrades happen when you choose. The chart and image are signed; see [verifying releases](SECURITY.md#verifying-releases).

### 3. Open it

Go to **`https://<your-hub>/services/dashboard/`**, or pick **Services → dashboard** in the hub's menu. You log in with your JupyterHub account. By default only hub admins can open it ([details](#who-can-see-it)).

That's all. If your `cull.timeout` isn't the default 3600, tell the dashboard so the idle bars match:

```sh
helm upgrade jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard -n jhub \
  --reuse-values --set cullTimeout=7200
```

> **No metrics-server?** Everything still works; only live CPU and memory usage is hidden. Most managed clusters (GKE, EKS, AKS) ship it already.

---

## Try it without a cluster

```sh
docker run --rm -p 8000:8000 -e DEMO=true ghcr.io/syed-usman/jupyterhub-kubernetes-dashboard
# open http://localhost:8000
```

Demo mode needs no login. Outside demo mode the image always requires JupyterHub login unless you explicitly set `DASHBOARD_AUTH=none`.

Or spin up a real Zero to JupyterHub on [kind](https://kind.sigs.k8s.io) with the dashboard installed, a core node, two user nodes and some running servers:

```sh
dev/up.sh dashboard      # kind + metrics-server + Z2JH + this dashboard
dev/spawn-users.sh 6     # create users and start six servers
# open http://localhost:8080/services/dashboard/  (log in as admin / dev)
```

---

## How it works

```mermaid
flowchart LR
  browser([Browser]) -->|/services/dashboard/| proxy[Z2JH proxy]
  proxy --> dash[Dashboard pod]
  dash -->|OAuth login,<br/>users &amp; servers,<br/>/hub/metrics| hub[Hub]
  dash -->|read-only:<br/>pods, nodes, PVCs,<br/>events, workloads| k8s[(Kubernetes API)]
  dash -->|pod &amp; node usage| ms[(metrics-server)]
  dash -. optional OTLP .-> otel[(OpenTelemetry<br/>collector)]
```

A small Python service (FastAPI) polls four sources every 15 seconds and joins them into one snapshot:

| Source | What it gives | How |
|---|---|---|
| JupyterHub REST API | users, servers, pending spawns, last activity, profiles | the service token Z2JH generates |
| `/hub/metrics` | spawn-time histogram, spawn failures, active users, request codes | same token, `read:metrics` scope |
| Kubernetes API | the chart's workloads, user pods and where they run, nodes, volumes, events, image-puller status | read-only RBAC |
| metrics-server | live CPU and memory per pod and node | optional |

It understands the conventions Z2JH and KubeSpawner use: the `component` labels on the chart's workloads, the `hub.jupyter.org/username` annotations on user pods and volumes, the `hub.jupyter.org/node-purpose` node label, and the init containers of the `continuous-image-puller` DaemonSet, which list exactly the images your profiles need. The React frontend is served by the same process, under the service's prefix.

History (the time-series charts) is kept in memory for the last 6 hours. Nothing is written to disk.

### Who can see it

The dashboard logs people in with JupyterHub OAuth, like any hub service. **JupyterHub decides who may open it.** A user needs the `access:services!service=dashboard` scope, which admins have. To let others in, give them a role in your Z2JH config:

```yaml
hub:
  loadRoles:
    dashboard-viewers:
      groups: [instructors]
      scopes: ["access:services!service=dashboard"]
```

You can narrow access further with `adminOnly: true`, or `allowedUsers` / `allowedGroups`, in the dashboard's values. These are enforced on every request, each viewer is re-checked against the hub every 5 minutes, and sessions last an hour (renewing is a silent redirect), so removing someone takes effect within minutes.

### What it can touch

- **Read-only.** The Kubernetes roles grant only `list`: on pods, PVCs, events, workloads and pod metrics in the hub's namespace, and cluster-wide on nodes, node metrics and **pods in all namespaces**. It needs every pod on a node to compute how much of that node is requested, and keeps only each pod's node, phase and resource requests. The permission itself still lets its ServiceAccount read other namespaces' pod specs, so if that is a concern set `rbac.allNamespacePods: false` (node requests then count only the hub's namespace) or `rbac.clusterWide: false` (no node panels). See the [chart README](charts/jupyterhub-dashboard/README.md#permissions) for each rule and why it exists.
- **No Secrets.** The dashboard cannot read Secrets. Kubernetes injects its hub token as an environment variable from the `hub` Secret.
- **The hub token** has only the four read scopes above. The dashboard cannot start or stop servers.
- **Network:** a NetworkPolicy lets in only the Z2JH proxy pods, plus scrapers you list in `metrics.allowFrom` (`networkPolicy.extraIngress` adds more). The pod carries `hub.jupyter.org/network-access-hub: "true"` so Z2JH's own policy lets it reach the hub.
- **`/metrics`** needs no login but contains no user names, and it sits outside the service's path, so the hub's proxy never routes browser traffic to it.
- Runs as non-root with a read-only root filesystem and all capabilities dropped.

---

## Metrics and alerts

The dashboard computes things Z2JH does not expose as metrics on its own: servers about to be culled, placeholder headroom, GPUs held by idle servers, user pods the hub has lost track of, images missing from nodes. They are served in Prometheus format at `/metrics` on the pod, and can also be pushed over OpenTelemetry.

### Prometheus

With [kube-prometheus-stack](https://github.com/prometheus-community/helm-charts/tree/main/charts/kube-prometheus-stack) or any prometheus-operator setup:

```yaml
# values for the dashboard chart
metrics:
  serviceMonitor:
    enabled: true
    labels: {release: kube-prometheus-stack}   # whatever your Prometheus selects on
  prometheusRule:
    enabled: true
    labels: {release: kube-prometheus-stack}
  allowFrom:                                    # let Prometheus through the NetworkPolicy
    - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: monitoring}}
```

Without the operator, scrape the `jupyterhub-dashboard` Service on port 8000, path `/metrics`, or set `metrics.scrapeAnnotations: true` for annotation-based discovery.

| Metric | Meaning |
|---|---|
| `jupyterhub_dashboard_servers{state}` | user servers running / spawning / stopping / orphaned (pods the hub does not know about) |
| `jupyterhub_dashboard_servers_near_cull` | servers idle for ≥ 80% of the cull timeout |
| `jupyterhub_dashboard_servers_gpu_idle` | servers holding GPUs and idle for 30 minutes or more |
| `jupyterhub_dashboard_placeholders_ready`, `_desired` | user-placeholder pods, i.e. room for new users |
| `jupyterhub_dashboard_components_unready{component}` | desired minus ready replicas per chart component |
| `jupyterhub_dashboard_images_missing` | pre-pulled images missing, summed over user nodes |
| `jupyterhub_dashboard_volumes_orphaned` | user volumes whose user no longer exists |
| `jupyterhub_dashboard_user_nodes_{cpu,memory}_requested_ratio{node}` | requested / allocatable per user node |
| `jupyterhub_dashboard_user_nodes_gpu_{requested,allocatable}{node}` | GPUs per user node |
| `jupyterhub_dashboard_spawn_duration_p95_seconds` | p95 spawn time since the hub started |
| `jupyterhub_dashboard_source_up{source}` | 1 if the Kubernetes API, hub API, hub metrics or metrics-server answered |
| `jupyterhub_dashboard_snapshot_age_seconds` | time since the last successful poll |

No metric carries a user name. The hub's own metrics (`jupyterhub_*` at `/hub/metrics`) complement these; the prefix keeps them apart.

### Alerts

`metrics.prometheusRule.enabled: true` installs these, scoped to the release's namespace. Add your own routing labels with `metrics.prometheusRule.alertLabels`, and more rules with `extraRules`.

| Alert | Fires when | Severity |
|---|---|---|
| `JupyterHubComponentUnready` | a chart component has had unready pods for 10 minutes | warning |
| `JupyterHubNoHeadroom` | placeholders are configured but none is running, for 20 minutes | warning |
| `JupyterHubOrphanedUserPods` | user pods the hub does not know about, for 30 minutes | warning |
| `JupyterHubGPUsExhausted` | every GPU on user nodes is requested, for 15 minutes | warning |
| `JupyterHubIdleGPUServers` | servers have held GPUs while idle, for an hour | info |
| `JupyterHubImagesNotPrePulled` | pre-pulled images missing from nodes, for 30 minutes | info |
| `JupyterHubSlowSpawns` | p95 spawn time above 5 minutes, for 30 minutes | info |
| `JupyterHubDashboardSourceDown` | the dashboard cannot read the Kubernetes or hub API, for 10 minutes | warning |
| `JupyterHubDashboardStale` | no successful poll for 5 minutes | warning |

The rules are checked and unit-tested with `promtool` in CI (`dev/check-alerts.sh`).

### OpenTelemetry

The same gauges (named `jupyterhub.servers`, `jupyterhub.servers.near_cull`, ...) can be pushed to an OTLP endpoint such as [Grafana Alloy](https://grafana.com/docs/alloy/) or an [OpenTelemetry Collector](https://opentelemetry.io/docs/collector/), and the dashboard's HTTP API is traced:

```sh
helm upgrade jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard -n jhub \
  --reuse-values --set otel.endpoint=http://alloy.monitoring:4318
```

Standard `OTEL_*` environment variables work via `extraEnv`. Without an endpoint, nothing is exported.

---

## Compared to other tools

| | This dashboard | [jupyterhub/grafana-dashboards](https://github.com/jupyterhub/grafana-dashboards) | JupyterHub admin page | Kubernetes dashboards (Headlamp, Lens, k9s) |
|---|---|---|---|---|
| Needs | one `helm install` | Prometheus and Grafana | nothing | the tool, cluster credentials |
| Per-user servers with usage, idle time and cull countdown | yes | aggregated | start / stop, no usage | pods, no hub context |
| Z2JH concepts (node pools, placeholders, image puller, profiles) | yes | partly | no | no |
| "What needs attention" with reasons | yes | via your own alerts | no | no |
| Long-term history | 6 hours in memory, or Prometheus via `/metrics` | yes | no | no |
| Who can open it | JupyterHub login | Grafana users | hub admins | cluster users |

They work well together: Grafana for history and capacity planning, the dashboard for what is happening now and why, and the admin page for acting on users. The dashboard's `/metrics` adds the Z2JH-specific signals to the same Prometheus that feeds Grafana.

## Scale

What one poll costs the dashboard process, measured with `scripts/benchmark.py` (Apple M-series, Python 3.13). The Kubernetes and hub API calls come on top; pods in other namespaces are listed only for the nodes the hub uses.

| Hub users | Running servers | Nodes | Other teams' pods | Snapshot | `/metrics` | Browser download (gzip) | Peak memory |
|---|---|---|---|---|---|---|---|
| 200 | 60 | 3 | 500 | 4 ms | 1 ms | 4 KiB | 1 MiB |
| 1,000 | 300 | 11 | 2,000 | 16 ms | <1 ms | 12 KiB | 3 MiB |
| 5,000 | 1,000 | 34 | 5,000 | 57 ms | 1 ms | 44 KiB | 12 MiB |
| 20,000 | 3,000 | 101 | 10,000 | 162 ms | 3 ms | 154 KiB | 42 MiB |

The default 384 MiB memory limit leaves plenty of room up to that size, including 6 hours of history. One replica serves any number of viewers; each open tab fetches the compressed snapshot once per poll interval.

---

## Configuration

Chart values (`helm show values oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard`):

| Value | Default | |
|---|---|---|
| `hub.serviceName` | `dashboard` | The key under `hub.services` in your Z2JH config. Also sets the URL `/services/<name>/`. |
| `hub.apiUrl` | `http://hub:8081/hub/api` | The hub's API inside the cluster. |
| `hub.tokenSecret.name` / `.key` | `hub` / `hub.services.<serviceName>.apiToken` | Where the service token lives. The default is where Z2JH puts it. |
| `cullTimeout` | `3600` | Your Z2JH `cull.timeout`, for the idle bars and the "will be culled soon" warning. |
| `hub.baseUrl` | `/` | Your Z2JH `hub.baseUrl`, if the hub is served under a path. |
| `auth` | `jupyterhub` | `none` disables login entirely: anyone who reaches it through the hub sees everything. Only for a local dev cluster. |
| `adminOnly` | `false` | Only hub admins may open the dashboard. |
| `allowedUsers`, `allowedGroups` | `[]` | Narrow access beyond JupyterHub's service permissions. |
| `cookieSecret.existingSecret` | `""` | Bring your own session-signing Secret (Argo CD, Flux). |
| `pollInterval`, `historyHours` | `15`, `6` | Seconds between polls; hours of history kept in memory. |
| `otel.endpoint` | `""` | OTLP/HTTP endpoint for metrics and traces. |
| `rbac.clusterWide` | `true` | List nodes and node metrics. Without it, node panels stay empty. |
| `rbac.allNamespacePods` | `true` | List pods in all namespaces, for each node's requested resources. |
| `nodes.selector` | `""` | Label selector for the nodes to show, for shared clusters with unlabelled pools. |
| `metrics.serviceMonitor.enabled` | `false` | Create a prometheus-operator ServiceMonitor. |
| `metrics.prometheusRule.enabled` | `false` | Create a PrometheusRule with the alerts below. |
| `metrics.allowFrom` | `[]` | NetworkPolicy peers allowed to scrape `/metrics`. |
| `networkPolicy.enabled` | `true` | Only the Z2JH proxy pods may reach the dashboard. |

This is the short list. Every value, the environment variables behind them and the exact RBAC rules are in the [chart README](charts/jupyterhub-dashboard/README.md).

If you install the hub with a `fullnameOverride` or into a different namespace from the dashboard, set `hub.apiUrl` and `hub.tokenSecret.name` to match. If your hub runs under a path (`hub.baseUrl` in Z2JH), set the same `hub.baseUrl` here.

---

## Upgrade and uninstall

```sh
helm upgrade jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard -n jhub --reuse-values
helm uninstall jupyterhub-dashboard -n jhub
```

After uninstalling, remove the `dashboard` entries under `hub.services` and `hub.loadRoles` from your Z2JH config and upgrade the hub. History lives in memory, so an upgrade or restart starts the charts from empty. The dashboard runs as a single replica; a short gap during upgrades is expected.

## Troubleshooting

Each data source shows a status light in the page header; hover it for the error. Logs: `kubectl -n jhub logs deploy/jupyterhub-dashboard`. Common problems, from "404 on /services/dashboard/" to "node panels are empty", are covered in [docs/troubleshooting.md](docs/troubleshooting.md).

## Privacy

Anyone who can open the dashboard sees **every** user's name, server state, activity times, profile, resource use and volumes, plus recent namespace events. Grant `access:services!service=dashboard` accordingly. The dashboard stores nothing on disk, sets one session cookie for the viewer, and exported OpenTelemetry metrics carry node and component names but no user names.

---

## Contributing

Contributions are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) covers the project layout, local setup (including a no-cluster demo mode and a full Z2JH on kind), tests and the release process. [docs/architecture.md](docs/architecture.md) explains how the pieces fit together. Please report security issues privately as described in [SECURITY.md](SECURITY.md).

Quick start:

```sh
cd frontend && npm install && npm run build          # the backend serves this build
cd ../backend && uv venv && uv pip install -e '.[dev,otel]'
.venv/bin/python -m jupyterhub_k8s_dashboard --demo  # http://localhost:8000
```

The demo mode does not fake the final page. It generates the raw Kubernetes objects, hub users and Prometheus text a real deployment would produce and runs them through the same code as a live cluster.

## Support

If the dashboard saves your team time on a busy teaching morning, a coffee helps keep it going:

<a href="https://buymeacoffee.com/syedusman"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" height="44" alt="Buy me a coffee" /></a>

## License

[BSD 3-Clause](LICENSE), the same as JupyterHub.

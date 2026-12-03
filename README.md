# JupyterHub Kubernetes Dashboard

**An operations dashboard for [Zero to JupyterHub](https://z2jh.jupyter.org) deployments.** It shows who is running what, what each server costs your nodes, what the chart's own components are doing, and what needs your attention, on one page you open from the hub's own **Services** menu.

[![CI](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/actions/workflows/ci.yml/badge.svg)](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/actions/workflows/ci.yml)
[![Live demo](https://img.shields.io/badge/live%20demo-open-41c7e0)](https://syed-usman.github.io/jupyterhub-kubernetes-dashboard/)
[![License](https://img.shields.io/badge/license-BSD--3--Clause-blue)](LICENSE)

**[→ Open the live demo](https://syed-usman.github.io/jupyterhub-kubernetes-dashboard/)** (a simulated cluster, no install needed)

![The dashboard on a busy teaching morning](docs/images/dashboard-dark.png)

It installs next to your existing hub with **one `helm install` and ten lines of config**. There are no tokens to create and no extra database. It is read-only by design.

---

## What you get

**What needs attention, sorted by severity.** Components that are not ready, servers stuck spawning or crash-looping, nodes that are cordoned or not ready, images the pre-puller has not pulled yet, low headroom, servers about to be culled, and volumes that belong to deleted users.

![Needs attention](docs/images/attention.png)

**Every user server**, with what it uses against its limits, which node and profile it runs on, and an idle bar that fills toward your `cull.timeout`.

![User servers](docs/images/servers.png)

**Nodes the way Z2JH sees them.** Core and user pools (from `hub.jupyter.org/node-purpose`), requested CPU and memory against allocatable with live usage marked on each bar, user servers and placeholder pods per node.

![Nodes](docs/images/nodes.png)

**The chart's own components:** hub, proxy, autohttps, user-scheduler, the image pullers and the user placeholders, plus a **spawn-time histogram** from the hub's own metrics.

![Components and spawn time](docs/images/components-spawns.png)

Also on the page: running and active servers over time, user-node capacity over time, which pre-pulled images are present on which node, every user volume with orphans flagged, and recent namespace events. There is a light theme too.

<details>
<summary>Full page, light theme</summary>

![Light theme](docs/images/dashboard-light.png)
![Full page](docs/images/full-page.png)

</details>

---

## Install

You need a working Zero to JupyterHub release (chart 3.x or 4.x). Both steps use the namespace your hub runs in.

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
helm install jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard -n jhub
```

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

A small Python service (FastAPI) polls three sources every 15 seconds and joins them into one snapshot:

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

You can narrow access further with `allowedUsers` / `allowedGroups` in the dashboard's values.

### What it can touch

- **Read-only.** The Kubernetes role grants only `get` and `list` on pods, PVCs, events and workloads in the hub's namespace, plus nodes and node metrics cluster-wide (`rbac.clusterWide: false` turns that off). It has no access to Secrets: its token is mounted by the kubelet from the `hub` Secret.
- **The hub token** has only the four read scopes above. The dashboard cannot start or stop servers.
- **Network:** a NetworkPolicy lets in only the Z2JH proxy. The pod carries `hub.jupyter.org/network-access-hub: "true"` so Z2JH's own policy lets it reach the hub.
- Runs as non-root with a read-only root filesystem and all capabilities dropped.

---

## OpenTelemetry

The dashboard computes signals nothing else in a Z2JH deployment emits. Point it at an OTLP endpoint, such as [Grafana Alloy](https://grafana.com/docs/alloy/) or an [OpenTelemetry Collector](https://opentelemetry.io/docs/collector/), and you can graph and alert on them next to everything else:

```sh
helm upgrade jupyterhub-dashboard oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard -n jhub \
  --reuse-values --set otel.endpoint=http://alloy.monitoring:4318
```

| Metric | Meaning |
|---|---|
| `jupyterhub.servers{state}` | user servers running / spawning / stopping |
| `jupyterhub.servers.near_cull` | servers idle for ≥ 80% of the cull timeout |
| `jupyterhub.placeholders.ready` | ready user-placeholder pods, i.e. room for new users |
| `jupyterhub.components.unready{component}` | desired minus ready replicas per chart component |
| `jupyterhub.images.missing` | pre-pulled images missing, summed over user nodes |
| `jupyterhub.volumes.orphaned` | user volumes whose user no longer exists |
| `jupyterhub.user_nodes.{cpu,memory}.requested_ratio{node}` | requested / allocatable per user node |
| `jupyterhub.spawn.duration.p95` | p95 spawn time since the hub started |

The dashboard's own HTTP API is traced too. Standard `OTEL_*` environment variables work via `extraEnv`. Without an endpoint, nothing is exported.

---

## Configuration

Chart values (`helm show values oci://ghcr.io/syed-usman/charts/jupyterhub-dashboard`):

| Value | Default | |
|---|---|---|
| `hub.serviceName` | `dashboard` | The key under `hub.services` in your Z2JH config. Also sets the URL `/services/<name>/`. |
| `hub.apiUrl` | `http://hub:8081/hub/api` | The hub's API inside the cluster. |
| `hub.tokenSecret.name` / `.key` | `hub` / `hub.services.<serviceName>.apiToken` | Where the service token lives. The default is where Z2JH puts it. |
| `cullTimeout` | `3600` | Your Z2JH `cull.timeout`, for the idle bars and the "will be culled soon" warning. |
| `auth` | `jupyterhub` | `none` disables login (only for `kubectl port-forward` on a dev cluster). |
| `allowedUsers`, `allowedGroups` | `[]` | Narrow access beyond JupyterHub's service permissions. |
| `pollInterval`, `historyHours` | `15`, `6` | Seconds between polls; hours of history kept in memory. |
| `otel.endpoint` | `""` | OTLP/HTTP endpoint for metrics and traces. |
| `rbac.clusterWide` | `true` | Read nodes and node metrics. Without it, node panels stay empty. |
| `networkPolicy.enabled` | `true` | Only the Z2JH proxy may reach the dashboard. |

If you install the hub with a `fullnameOverride` or into a different namespace from the dashboard, set `hub.apiUrl` and `hub.tokenSecret.name` to match.

---

## Development

```sh
# backend (Python 3.11+)
cd backend && uv venv && uv pip install -e '.[dev,otel]'
.venv/bin/pytest && .venv/bin/ruff check .
.venv/bin/python -m jupyterhub_k8s_dashboard --demo        # http://localhost:8000

# frontend (Node 22); proxies /api to the backend above
cd frontend && npm install && npm run dev

# against a real cluster: uses your current kubeconfig context
kubectl -n jhub port-forward svc/hub 8081:8081 &
JUPYTERHUB_API_URL=http://localhost:8081/hub/api JUPYTERHUB_API_TOKEN=... NAMESPACE=jhub \
  .venv/bin/python -m jupyterhub_k8s_dashboard
```

The demo mode does not fake the final page. It generates the raw Kubernetes objects, hub users and Prometheus text a real deployment would produce and runs them through the same code as a live cluster. `scripts/screenshot.py` regenerates the images in this README.

Releases: push a `v*` tag. CI builds a multi-arch image and the Helm chart, publishes both to GHCR, and rebuilds the live demo on GitHub Pages.

## License

[BSD 3-Clause](LICENSE), the same as JupyterHub.

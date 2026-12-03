# Architecture

The dashboard is one container: a Python (FastAPI) process that polls JupyterHub and Kubernetes, joins what it finds into a single snapshot, keeps a few hours of history in memory, and serves a React single-page app that renders it. There is no database and nothing is written to disk.

```mermaid
flowchart LR
  subgraph pod[Dashboard pod]
    direction TB
    collector[Collector<br/>poll loop] --> snapshot[build_snapshot]
    snapshot --> state[(latest snapshot<br/>+ history deque)]
    state --> api[FastAPI<br/>/api/*]
    api --> spa[React app<br/>static/]
    auth[HubAuth<br/>OAuth + session cookie] --- api
  end
  collector -->|users, servers| hubapi[Hub REST API]
  collector -->|/hub/metrics| hubm[Hub Prometheus metrics]
  collector -->|list pods, nodes, PVCs,<br/>events, workloads| k8s[(Kubernetes API)]
  collector -->|metrics.k8s.io| ms[(metrics-server)]
  state -. optional .-> otel[(OTLP endpoint)]
  browser([Browser]) -->|/services/dashboard/| proxy[Z2JH proxy] --> api
  auth <-->|OAuth| hubapi
```

## Backend

`backend/jupyterhub_k8s_dashboard/`

| Module | Role |
|---|---|
| `__main__.py` | CLI: `--host`, `--port`, `--demo`, `--dump-demo DIR`. Env `HOST`, `PORT`, `LOG_LEVEL`. Starts uvicorn. |
| `config.py` | `Settings`, read from environment variables (see below). |
| `app.py` | `create_app()`: the FastAPI app, routes, static files, `/healthz`. |
| `collector.py` | The poll loop. Every `POLL_INTERVAL` seconds it fetches all sources in parallel, builds a snapshot, appends a history point, and records per-source status. |
| `k8s.py` | `fetch_cluster()`: list calls against the Kubernetes API (the client is synchronous and runs in a worker thread). Failures are recorded per resource, not raised. |
| `hub.py` | `HubClient`: paginated `/users` with server models, `/metrics`, and the hub version. `parse_hub_metrics()` turns Prometheus text into spawn statistics. |
| `snapshot.py` | Pure functions that turn raw objects into the data model. Almost all domain logic lives here: Kubernetes quantity parsing, Z2JH component detection, node pools and requests, image-puller coverage, orphaned volumes, server state and idle time. |
| `models.py` | Pydantic models for the snapshot and history. Mirrored by `frontend/src/types.ts`. |
| `auth.py` | `HubAuth`: JupyterHub OAuth code flow, signed state cookie, signed session cookie, optional user and group allow-lists. |
| `otel.py` | Optional OpenTelemetry export of derived gauges and FastAPI tracing. Imported only when an OTLP endpoint is configured and the `[otel]` extra is installed. |
| `demo.py` | A synthetic Z2JH deployment: raw pods, nodes, PVCs, events, hub users and Prometheus text that change over time. Used by demo mode, by the GitHub Pages build and by tests. |

### One poll

1. `Collector._collect` runs three things concurrently:
   - `k8s.fetch_cluster`: pods, PVCs, events, Deployments, DaemonSets and StatefulSets in the hub namespace; nodes and pods cluster-wide (if allowed); pod and node metrics from `metrics.k8s.io`; the server version.
   - `HubClient.users()`: every user with their servers, activity and profile.
   - `HubClient` metrics: the hub's `/metrics`, parsed for the spawn-duration histogram and failures.
2. `snapshot.build_snapshot` joins them. User pods are matched to hub users by the `hub.jupyter.org/username` annotation. Volumes are matched the same way and flagged as orphaned when the hub no longer has that user. Chart components are recognised by their `component` label, node pools by `hub.jupyter.org/node-purpose`, and the images each user node should have come from the init containers of the `continuous-image-puller` DaemonSet.
3. The snapshot replaces the previous one, and a small `HistoryPoint` (server counts, requested and used CPU and memory) is appended to a bounded deque of `HISTORY_HOURS × 3600 / POLL_INTERVAL` entries.
4. If OpenTelemetry is on, observable gauges read from the latest snapshot when the exporter collects.

Each source's success or error is stored in `snapshot.sources`, which the page shows as status lights. A failing source leaves its panels empty but never blocks the others.

### HTTP API

All paths are relative to the service prefix (`/services/<name>/`).

| Path | Auth | Returns |
|---|---|---|
| `/` | session, otherwise redirect to hub OAuth | the React app |
| `assets/*` | none | built JS and CSS |
| `api/snapshot` | session | the latest `Snapshot` (503 until the first poll completes) |
| `api/history` | session | `HistoryPoint[]` |
| `api/me` | session | the logged-in user and the dashboard version |
| `oauth_callback` | | OAuth redirect target |
| `healthz` (also at `/healthz`) | none | `{"ok": true}` once a snapshot exists, otherwise 503 |

### Authentication

With `DASHBOARD_AUTH=jupyterhub` the dashboard is a standard JupyterHub OAuth client (`service-<name>`):

1. An unauthenticated request to `/` redirects to `{hub}/api/oauth2/authorize` with a random `state` kept in a signed, short-lived cookie.
2. The hub checks that the user has `access:services!service=<name>` and redirects back to `oauth_callback`.
3. The dashboard exchanges the code for a token, reads `/hub/api/user`, checks the optional allow-lists, and sets `jhdash-session`: an `itsdangerous`-signed, `HttpOnly`, `SameSite=Lax` cookie holding the user's name, admin flag and groups, valid for 12 hours. The OAuth token itself is discarded.

The cookie key comes from `DASHBOARD_COOKIE_SECRET` (generated by the chart), or is derived from the API token if that is unset. The service's API token is only ever used server-side.

### Configuration

| Variable | Default | Chart value |
|---|---|---|
| `JUPYTERHUB_API_URL` | `http://hub:8081/hub/api` | `hub.apiUrl` |
| `JUPYTERHUB_API_TOKEN` | empty | from `hub.tokenSecret` |
| `JUPYTERHUB_SERVICE_PREFIX` | `/` | `/services/<hub.serviceName>/` |
| `JUPYTERHUB_CLIENT_ID` | `service-dashboard` | `service-<hub.serviceName>` |
| `JUPYTERHUB_BASE_URL_HUB` | `/hub/` | via `extraEnv` |
| `DASHBOARD_AUTH` | `none` | `auth` (chart default `jupyterhub`) |
| `DASHBOARD_COOKIE_SECRET` | derived from the token | generated Secret |
| `DASHBOARD_ALLOWED_USERS`, `DASHBOARD_ALLOWED_GROUPS` | empty (comma-separated) | `allowedUsers`, `allowedGroups` |
| `NAMESPACE` | the pod's namespace | the pod's namespace |
| `CULL_TIMEOUT` | `3600` | `cullTimeout` |
| `POLL_INTERVAL` | `15` | `pollInterval` |
| `HISTORY_HOURS` | `6` | `historyHours` |
| `EVENT_WINDOW_MINUTES` | `120` | via `extraEnv` |
| `DEMO` | `false` | |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME` | unset | `otel.endpoint`, `otel.serviceName` |

Note that the backend on its own defaults to **no login** (`DASHBOARD_AUTH=none`), which is convenient for local development. The Helm chart always sets `jupyterhub`. If you run the image any other way, set `DASHBOARD_AUTH=jupyterhub` yourself.

## Frontend

`frontend/`: React 19, TypeScript and Vite, with no runtime dependencies besides React. Charts are hand-written SVG.

| File | Role |
|---|---|
| `src/main.tsx`, `src/App.tsx` | Entry point, layout, theme (saved in `localStorage` as `jhdash-theme`). |
| `src/api.ts` | Polls `api/snapshot`, `api/history` and `api/me` at the server's poll interval (at least 5 s). On 401 it reloads, which sends the user through OAuth again. In the demo build it reads `demo/*.json` instead. |
| `src/insights.ts` | The rules behind "Needs attention": unready components, stuck or crash-looping servers, node problems, missing images, low headroom, servers about to be culled, orphaned volumes. |
| `src/components/sections.tsx` | Every panel on the page. |
| `src/components/charts.tsx` | `LineChart`, `Histogram`, `Meter`, `Sparkline`. |
| `src/format.ts` | Bytes, CPU and duration formatting. |
| `src/types.ts` | TypeScript copy of `models.py`. |
| `src/styles.css` | Dark and light themes as CSS variables. |

All URLs are relative (`base: "./"`), so the same build works under any service prefix. `npm run build` writes into `backend/jupyterhub_k8s_dashboard/static/`, where the backend serves it. `npm run build:demo` produces the static GitHub Pages site in `dist-demo/`.

## Helm chart

`charts/jupyterhub-dashboard/` creates a Deployment (one replica), a Service, a ServiceAccount with a namespaced Role and an optional ClusterRole, a NetworkPolicy, and a Secret holding the cookie key. The hub token is not copied: the Deployment reads it straight from Z2JH's `hub` Secret with `secretKeyRef`. See the [chart README](../charts/jupyterhub-dashboard/README.md) for values and permissions.

## CI and releases

| Workflow | Trigger | What it does |
|---|---|---|
| `ci.yml` | push to `main`, pull requests | backend `ruff check`, `ruff format --check`, `pytest`; frontend typecheck and build; `helm lint` and `helm template`; Docker build without push |
| `pages.yml` | push to `main`, manual | dumps demo data with `--dump-demo`, builds the demo site, deploys it to GitHub Pages |
| `release.yml` | `v*` tag, manual | builds and pushes the amd64 + arm64 image as `:<version>` and `:latest`, packages and pushes the chart to `oci://ghcr.io/<owner>/charts`, creates a GitHub release |

## Design choices

- **Read-only.** No write verbs, no Secret access, no hub admin scopes. This keeps the blast radius small and the install easy to approve.
- **Poll, don't watch.** A full list every 15 seconds is simple and stateless, and fine for typical teaching and research hubs. Very large clusters are the main reason to move to informers later.
- **Memory only.** History is a convenience, not a monitoring system. For long-term data, export to OpenTelemetry.
- **Demo mode runs the real pipeline.** `demo.py` produces raw API objects rather than page data, so the demo, the GitHub Pages site and the tests all exercise the same joining logic as production.

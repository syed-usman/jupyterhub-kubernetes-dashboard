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
| `k8s.py` | `ClusterReader`: one long-lived API client making paged, time-limited list calls (synchronous, run in a worker thread). Pods from other namespaces are reduced to node, phase and requests (`slim_pod`). Failures are recorded per resource, not raised. |
| `prom.py` | Serves `otel.gauges()` in Prometheus format at `/metrics`, with a `jupyterhub_dashboard_` prefix. |
| `hub.py` | `HubClient`: paginated `/users` (optionally `state=active`), single-user lookups, `/metrics`, and the hub version. `parse_hub_metrics()` turns Prometheus text into spawn statistics. |
| `snapshot.py` | Pure functions that turn raw objects into the data model. Almost all domain logic lives here: Kubernetes quantity parsing, Z2JH component detection, node pools and requests, image-puller coverage, orphaned volumes, server state and idle time. |
| `models.py` | Pydantic models for the snapshot and history. Mirrored by `frontend/src/types.ts`. |
| `auth.py` | `HubAuth`: JupyterHub OAuth code flow, signed state cookie, signed session cookie, optional user and group allow-lists. |
| `otel.py` | Optional OpenTelemetry export of derived gauges and FastAPI tracing. Imported only when an OTLP endpoint is configured and the `[otel]` extra is installed. |
| `demo.py` | A synthetic Z2JH deployment: raw pods, nodes, PVCs, events, hub users and Prometheus text that change over time. Used by demo mode, by the GitHub Pages build and by tests. |

### One poll

1. `Collector._collect` runs three things concurrently, the whole poll bounded by a timeout:
   - `ClusterReader.fetch`: pods, PVCs, events, Deployments, DaemonSets and StatefulSets in the hub namespace; the nodes that matter to the hub (labelled with the node purpose, running a pod from the hub's namespace, or matching `NODE_SELECTOR`) and the active pods on them in every namespace (if allowed; one cluster-wide list when every node matters, otherwise one list per node); pod and node metrics from `metrics.k8s.io`; the server version.
   - Hub users: those with active servers on every poll, and every user every `FULL_USER_LIST_EVERY` polls (for totals and orphaned volumes).
   - The hub's `/metrics`, parsed for the spawn-duration histogram and failures.
2. `snapshot.build_snapshot` joins them. User pods are matched to hub servers by the `hub.jupyter.org/username` and `servername` annotations; pods with no matching hub server are listed as `orphaned`. Volumes are matched by annotation and flagged as orphaned when the hub no longer has that user. Node requests follow the scheduler's formula (containers, init containers, sidecars and pod overhead), for CPU, memory and GPUs. Chart components are recognised by their `component` label, node pools by `hub.jupyter.org/node-purpose`, and the images each user node should have come from the init containers of the `continuous-image-puller` DaemonSet.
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
| `healthz` (also at `/healthz`) | none | `{"ok": true}` while data is fresh; 503 before the first snapshot or when polling has stalled |

### Authentication

With `DASHBOARD_AUTH=jupyterhub` the dashboard is a standard JupyterHub OAuth client (`service-<name>`):

1. An unauthenticated request to `/` redirects to `{hub}/api/oauth2/authorize` with a random `state` kept in a signed, short-lived cookie.
2. The hub checks that the user has `access:services!service=<name>` and redirects back to `oauth_callback`.
3. The dashboard exchanges the code for a token, reads `/hub/api/user`, checks `adminOnly` and the allow-lists, and sets `jhdash-session`: an `itsdangerous`-signed, `HttpOnly`, `SameSite=Lax` cookie (and `Secure` over HTTPS) holding the user's name, admin flag and groups, valid for one hour. The OAuth token itself is discarded.
4. On every request the policy is checked again, and every 5 minutes the user is looked up with the service token: a deleted user is logged out, and admin and group changes apply.

The cookie key comes from `DASHBOARD_COOKIE_SECRET` (generated by the chart, or your own Secret), or is derived from the API token if that is unset. The service's API token is only ever used server-side.

### Configuration

| Variable | Default | Chart value |
|---|---|---|
| `JUPYTERHUB_API_URL` | `http://hub:8081/hub/api` | `hub.apiUrl` |
| `JUPYTERHUB_API_TOKEN` | empty | from `hub.tokenSecret` |
| `JUPYTERHUB_BASE_URL` | `/` | `hub.baseUrl` |
| `JUPYTERHUB_SERVICE_PREFIX` | `/` | `<hub.baseUrl>services/<hub.serviceName>/` |
| `JUPYTERHUB_CLIENT_ID` | `service-dashboard` | `service-<hub.serviceName>` |
| `JUPYTERHUB_BASE_URL_HUB` | `<JUPYTERHUB_BASE_URL>hub/` | via `extraEnv` |
| `DASHBOARD_AUTH` | `jupyterhub` (`none` in demo mode) | `auth` |
| `DASHBOARD_ADMIN_ONLY` | `false` | `adminOnly` |
| `DASHBOARD_COOKIE_SECRET` | derived from the token | generated or `cookieSecret.existingSecret` |
| `DASHBOARD_ALLOWED_USERS`, `DASHBOARD_ALLOWED_GROUPS` | empty (comma-separated) | `allowedUsers`, `allowedGroups` |
| `DASHBOARD_SESSION_MAX_AGE`, `DASHBOARD_SESSION_RECHECK` | `3600`, `300` | via `extraEnv` |
| `DASHBOARD_COOKIE_SECURE` | `auto` | via `extraEnv` |
| `NAMESPACE` | the pod's namespace | the pod's namespace |
| `READ_ALL_NAMESPACE_PODS` | `true` | `rbac.clusterWide` and `rbac.allNamespacePods` |
| `K8S_REQUEST_TIMEOUT` | `30` | via `extraEnv` |
| `CULL_TIMEOUT` | `3600` (`0` = off) | `cullTimeout` |
| `POLL_INTERVAL` | `15` | `pollInterval` |
| `HISTORY_HOURS` | `6` | `historyHours` |
| `EVENT_WINDOW_MINUTES` | `120` | `eventWindowMinutes` |
| `FULL_USER_LIST_EVERY` | `4` | via `extraEnv` |
| `LOG_LEVEL` | `INFO` | `logLevel` |
| `FORWARDED_ALLOW_IPS` | `*` | via `extraEnv` |
| `DEMO` | `false` | |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME` | unset | `otel.endpoint`, `otel.serviceName` |

Only these names are read from the environment; generic names such as `AUTH` or `BASE_URL` are ignored. Login is on by default; `DASHBOARD_AUTH=none` turns it off and logs a warning.

## Frontend

`frontend/`: React 19, TypeScript and Vite, with no runtime dependencies besides React. Charts are hand-written SVG.

| File | Role |
|---|---|
| `src/main.tsx`, `src/App.tsx` | Entry point, layout, theme (saved in `localStorage` as `jhdash-theme`). |
| `src/api.ts` | Polls `api/snapshot`, `api/history` and `api/me` at the server's poll interval (at least 5 s), with a timeout per request, pausing while the tab is hidden. On 401 it reloads, which sends the user through OAuth again; 503 means the backend is still warming up. In the demo build it reads `demo/*.json` instead. |
| `src/insights.ts` | The rules behind "Needs attention": unready components, stuck or crash-looping servers, pods the hub does not know, node problems, missing images, low headroom, servers about to be culled, orphaned volumes. Unit-tested in `insights.test.ts`. |
| `src/constants.ts` | Every threshold the page uses, in one place. |
| `src/components/panels/` | One file per panel; `sections.tsx` re-exports them. Each panel renders inside an error boundary. |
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
| `ci.yml` | push to `main`, pull requests, called by `release.yml` | backend `ruff check`, `ruff format --check`, `pytest`; frontend `vitest`, typecheck and build; `helm lint` and several `helm template` renders; Docker build plus a demo-mode smoke test |
| `pages.yml` | push to `main`, manual | dumps demo data with `--dump-demo`, builds the demo site, deploys it to GitHub Pages |
| `release.yml` | semver `v*` tag | runs CI first; builds and pushes the amd64 + arm64 image with SBOM and provenance as `:<version>` (and `:latest` for final releases); pushes the chart to `oci://ghcr.io/<owner>/charts`; signs both with cosign (keyless); creates a GitHub release |

All actions are pinned to commit SHAs and base images to digests; Dependabot proposes updates monthly.

## Design choices

- **Read-only.** No write verbs, no Secret access, no hub admin scopes. This keeps the blast radius small and the install easy to approve.
- **Poll, don't watch.** Paged list calls every 15 seconds are simple and stateless, and fine for typical teaching and research hubs: other namespaces' pods are filtered to active ones and slimmed, and only users with active servers are fetched every poll. Very large clusters are the main reason to move to informers later.
- **Memory only.** History is a convenience, not a monitoring system. For long-term data, export to OpenTelemetry.
- **Demo mode runs the real pipeline.** `demo.py` produces raw API objects rather than page data, so the demo, the GitHub Pages site and the tests all exercise the same joining logic as production.

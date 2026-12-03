# Contributing

Thanks for wanting to help. Bug reports, docs fixes, new checks for the "Needs attention" panel and support for more Z2JH setups are all welcome.

- **Questions and ideas:** open a [discussion](https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/discussions) or an issue.
- **Bugs:** open an issue with your Z2JH chart version, Kubernetes version, and what the dashboard showed versus what you expected. A redacted `GET /api/snapshot` response helps a lot.
- **Security problems:** do not open a public issue. See [SECURITY.md](SECURITY.md).

By taking part you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Project layout

```
backend/                 Python service (FastAPI): collects, joins and serves the data
  jupyterhub_k8s_dashboard/
    collector.py         polling loop and in-memory history
    k8s.py, hub.py       Kubernetes and JupyterHub API clients
    snapshot.py          turns raw objects into the page's data model (most logic lives here)
    models.py            the data model (mirrored in frontend/src/types.ts)
    config.py            settings, read from environment variables
    auth.py              JupyterHub OAuth for the browser
    otel.py              optional OpenTelemetry export
    demo.py              synthetic cluster for demo mode and tests
  tests/
frontend/                React + Vite + TypeScript single-page app
  src/components/panels/ one file per panel
  src/components/charts.tsx  hand-written SVG charts
  src/insights.ts        rules behind the "Needs attention" panel (tested in insights.test.ts)
  src/constants.ts       every threshold the page uses
  src/types.ts           mirrors backend models.py
charts/jupyterhub-dashboard/   Helm chart
dev/                     local Z2JH on kind, for end-to-end testing
docs/                    architecture notes and README images
scripts/screenshot.py    regenerates the README images from demo mode
scripts/benchmark.py     measures per-poll cost at different scales
```

See [docs/architecture.md](docs/architecture.md) for how the pieces fit together.

## Development setup

You need Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node 22.

### Backend

The backend serves the built frontend, so build it once first (`cd frontend && npm install && npm run build`). Without it, `/` answers `500 Frontend not built`.

```sh
cd backend
uv venv && uv pip install -e '.[dev,otel]'
.venv/bin/python -m jupyterhub_k8s_dashboard --demo   # http://localhost:8000, no cluster needed
```

Demo mode is not a mock of the page. It generates raw Kubernetes objects, hub users and Prometheus text and runs them through the same code as a live cluster, so it is the fastest way to work on almost anything.

### Frontend

```sh
cd frontend
npm install
npm run dev        # http://localhost:5173, proxies /api to the backend on :8000
```

The production build goes into `backend/jupyterhub_k8s_dashboard/static/` and is served by the backend:

```sh
npm run build      # typecheck + build
npm run build:demo # static build for GitHub Pages into dist-demo/
```

`build:demo` reads `public/demo/*.json`, which is generated, not committed:

```sh
backend/.venv/bin/python -m jupyterhub_k8s_dashboard --dump-demo frontend/public/demo
```

### A real cluster

`dev/up.sh` creates a [kind](https://kind.sigs.k8s.io) cluster with a core node and two user nodes, installs metrics-server and Z2JH, and with `dashboard` also builds and installs this chart:

```sh
dev/up.sh dashboard          # needs kind, helm, kubectl, docker; Z2JH_VERSION=... to pick a chart
dev/spawn-users.sh 6
# http://localhost:8080/services/dashboard/  (admin / dev)
kind delete cluster --name jhdash   # tear down
```

To run the backend from your machine against that cluster instead:

```sh
kubectl -n jhub port-forward svc/hub 8081:8081 &
JUPYTERHUB_API_URL=http://localhost:8081/hub/api \
JUPYTERHUB_API_TOKEN=dev-only-loadgen-token-do-not-use-in-production \
NAMESPACE=jhub backend/.venv/bin/python -m jupyterhub_k8s_dashboard
```

On Colima or Docker Desktop with several kind nodes, kube-proxy can fail with `too many open files`. Raise the VM's inotify limit: `sudo sysctl -w fs.inotify.max_user_instances=512`.

## Before you open a pull request

```sh
cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest
cd frontend && npm test && npm run typecheck
helm lint charts/jupyterhub-dashboard
dev/check-alerts.sh          # renders the PrometheusRule and runs promtool's checks and unit tests
```

`python scripts/benchmark.py` (with the backend's virtualenv) measures how a poll scales with users, nodes and pods; run it when you touch `snapshot.py` or `k8s.py`.

CI runs the same checks.

- **Keep it read-only.** The dashboard must never gain write access to Kubernetes or admin scopes on the hub. Changes that widen RBAC or hub scopes need a clear reason in the PR.
- **Add a test** for new logic. Backend tests build raw Kubernetes objects with small helpers (see `tests/test_snapshot.py`), so a new case is usually a few lines; frontend rules and formatting are tested with Vitest in `src/insights.test.ts`.
- **Data model changes** go in both `backend/.../models.py` and `frontend/src/types.ts`.
- **UI changes:** include a screenshot, and check both themes. `python scripts/screenshot.py` regenerates the README images.
- **Chart changes:** bump `version` in `Chart.yaml` and document new values in the chart README and the configuration table.
- Add a line to the `Unreleased` section of [CHANGELOG.md](CHANGELOG.md).

Small, focused PRs are reviewed fastest.

## Releasing (maintainers)

1. Set the version in `backend/pyproject.toml`, `backend/jupyterhub_k8s_dashboard/__init__.py`, `frontend/package.json` and `charts/jupyterhub-dashboard/Chart.yaml` (`version` and `appVersion`).
2. Move the `Unreleased` entries in `CHANGELOG.md` under the new version.
3. Commit, then tag and push: `git tag v0.2.0 && git push origin v0.2.0`.

The release workflow takes the version from the tag, builds the `linux/amd64` + `linux/arm64` image, pushes it and the chart to GHCR, and creates a GitHub release with the packaged chart attached. The live demo on GitHub Pages is rebuilt separately on every push to `main`.

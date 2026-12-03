# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/). The image, the Python package and the Helm chart share one version.

## [Unreleased]

## [0.2.0] - 2026-12-03

### Added

- **Prometheus metrics** at `/metrics`: every derived signal (servers near cull, placeholder headroom, orphaned pods and volumes, missing images, GPUs, spawn p95), plus per-source health and data age, with a `jupyterhub_dashboard_` prefix and no user names. `metrics.serviceMonitor` and `metrics.allowFrom` for prometheus-operator setups, `metrics.scrapeAnnotations` for the rest.
- **Alerts:** `metrics.prometheusRule` installs nine ready-made alerts (unready components, no headroom, orphaned user pods, GPUs exhausted, idle GPU servers, images not pre-pulled, slow spawns, data source down, stale data), checked and unit-tested with `promtool` in CI.
- **GPUs:** requests and capacity per node and per server for `nvidia.com/gpu`, MIG slices, AMD and Intel GPUs; a GPU tile, GPU bars on nodes and a GPU column for servers; warnings when every GPU is taken and for idle servers holding GPUs. The live demo has a GPU pool.
- `nodes.selector` to choose which nodes to show on shared clusters.
- `values.schema.json`: unknown keys and wrong types fail the install instead of being ignored.
- Artifact Hub metadata, a "Compared to other tools" section, measured scale numbers (`scripts/benchmark.py`) and instructions for verifying release signatures.

### Changed

- Only nodes that matter to the hub are shown: those labelled `hub.jupyter.org/node-purpose` or running a pod from the hub's namespace. Pods in other namespaces are listed only for those nodes, which is much lighter on large shared clusters.
- API responses are gzip-compressed: the snapshot is about 20 times smaller on the wire.
- Snapshot building is about 9 times faster (resource quantities are parsed once).
- The `placeholders.ready` OpenTelemetry gauge no longer carries a `desired` attribute; `placeholders.desired` is its own gauge.

### Fixed

- Images that the pre-puller does not list (for example a custom image someone started) are no longer reported as "not pulled".

## [0.1.0] - 2026-12-03

First public release.

### Dashboard

- One-page operations dashboard for Zero to JupyterHub, opened from the hub's Services menu with JupyterHub OAuth.
- Needs-attention list: unready components, stuck or crash-looping servers, user pods the hub does not know about, node problems, images not yet pre-pulled, low placeholder headroom, servers about to be culled, orphaned user volumes.
- Panels for user servers (usage against limits, idle time against `cull.timeout`), nodes by Z2JH pool with scheduler-accurate requests, chart components, spawn-time histogram, image pre-pull coverage, volumes and recent events, with 6 hours of in-memory history.
- Each data source fails independently and is shown with a status light; a stale-data banner and a failing `/healthz` flag stalled collection.
- Light and dark themes meeting WCAG AA contrast, accessible charts, reduced-motion support.
- Optional OpenTelemetry export of derived metrics.
- Demo mode and a live demo on GitHub Pages.

### Security

- Login through JupyterHub is required by default (off only in demo mode, or with an explicit `DASHBOARD_AUTH=none`, which logs a warning).
- One-hour sessions; each viewer is re-checked against the hub every 5 minutes. Optional `adminOnly`, `allowedUsers` and `allowedGroups`, enforced on every request. `Secure`, `HttpOnly`, `SameSite=Lax` cookies.
- Kubernetes access is list-only and never touches Secrets. Listing pods in all namespaces (for node requests) can be turned off with `rbac.allNamespacePods: false`; foreign pods are reduced to node, phase and requests as soon as they are read.
- NetworkPolicy admitting only the Z2JH proxy, and a hardened pod security context.
- Images carry an SBOM and provenance; the image and chart are signed with cosign (keyless). Actions are pinned to commit SHAs and base images to digests.

### Helm chart

- Defaults match a stock Z2JH install. Options include `hub.baseUrl`, `cookieSecret.existingSecret` for GitOps tools, `image.digest`, `imagePullSecrets`, `serviceAccount.annotations`, `podLabels`, `eventWindowMinutes` and `logLevel`.

### Documentation

- README, chart README with every value and RBAC rule explained, architecture overview, troubleshooting guide, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, issue and pull request templates.

[Unreleased]: https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/releases/tag/v0.1.0

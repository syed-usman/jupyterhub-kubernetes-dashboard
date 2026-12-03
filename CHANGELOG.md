# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/). The image, the Python package and the Helm chart share one version.

## [Unreleased]

### Security

- Login is now on by default in the image too: `DASHBOARD_AUTH` defaults to `jupyterhub` (`none` only in demo mode), and running without login logs a warning.
- Only documented, upper-case environment variables are read; generic names such as `AUTH` or `BASE_URL` no longer change settings.
- Sessions last one hour instead of 12, and every viewer is re-checked against the hub every 5 minutes, so deleted users, lost admin rights and group changes apply quickly. The allow-lists are enforced on every request.
- New `adminOnly` option.
- Session and OAuth-state cookies are marked `Secure` over HTTPS. The OAuth callback answers 403 when the hub refuses the login and 502 when it is unreachable, instead of 500.
- The ClusterRole grants only `list`, and listing pods in all namespaces can be turned off with `rbac.allNamespacePods: false`. Pods from other namespaces are reduced to node, phase and requests as soon as they are read.
- The NetworkPolicy matches the Z2JH proxy by `app: jupyterhub` as well as `component: proxy`.
- Release images carry an SBOM and provenance, and the image and chart are signed with cosign. Actions are pinned to commit SHAs and base images to digests.

### Added

- `hub.baseUrl` for hubs served under a path.
- `cookieSecret.existingSecret` for Argo CD and Flux; the generated Secret is kept on uninstall.
- `image.digest`, `imagePullSecrets`, `serviceAccount.annotations`, `podLabels`, `eventWindowMinutes`, `logLevel`.
- User pods that the hub does not know about are listed as "not known to the hub" (`orphaned`) and raise an attention item.
- Frontend unit tests (Vitest), and a demo-mode smoke test of the image in CI.

### Fixed

- Node requests follow the scheduler's formula: init containers, sidecars and pod overhead are counted, and completed pods are ignored.
- A malformed resource quantity no longer breaks the whole snapshot.
- Named servers no longer show the user's default volume.
- The hub API light reports a missing `read:servers` scope instead of showing no servers.
- A hung Kubernetes call can no longer freeze collection: calls time out, a stuck poll is abandoned, and `/healthz` fails while data is stale. A failing first poll no longer stops the backend from starting.
- Large clusters: list calls are paged, and only users with active servers are fetched on every poll.
- `cullTimeout: 0` (culling off) no longer flags every server as about to be culled.
- The frontend survives one panel failing (error boundaries), times out requests, pauses polling in background tabs, shows a stale-data banner, follows the system colour scheme, and meets WCAG AA contrast in both themes. Charts have accessible names, meters expose their values, and motion respects `prefers-reduced-motion`.
- The image installs into a virtualenv without the source tree or pip, caches dependencies in their own layer, and has a health check.
- `:latest` moves only for final releases; release tags are validated as semver and the release runs CI first.

### Documentation

- Added CONTRIBUTING, SECURITY and CODE_OF_CONDUCT, issue and pull request templates, and Dependabot configuration.
- Added a chart README with every value and each RBAC rule explained, an architecture overview, and a troubleshooting guide.
- README: requirements table, accurate description of cluster-wide permissions (pods in all namespaces), upgrade and uninstall, privacy notes.

## [0.1.0]

First public release.

- One-page operations dashboard for Zero to JupyterHub, opened from the hub's Services menu with JupyterHub OAuth.
- Needs-attention list: unready components, stuck or crash-looping servers, node problems, images not yet pre-pulled, low placeholder headroom, servers about to be culled, orphaned user volumes.
- Panels for user servers (usage against limits, idle time against `cull.timeout`), nodes by Z2JH pool, chart components, spawn-time histogram, image pre-pull coverage, volumes and recent events, with 6 hours of in-memory history.
- Optional OpenTelemetry export of derived metrics.
- Helm chart with read-only RBAC, NetworkPolicy and a hardened pod security context.
- Demo mode and a live demo on GitHub Pages.

[Unreleased]: https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/syed-usman/jupyterhub-kubernetes-dashboard/releases/tag/v0.1.0

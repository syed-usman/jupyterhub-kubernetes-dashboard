# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/). The image, the Python package and the Helm chart share one version.

## [Unreleased]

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

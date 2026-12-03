#!/usr/bin/env bash
# Render the chart's PrometheusRule, then check and unit-test it with promtool.
# Needs helm, python3 with PyYAML, and promtool (or docker, to run it from prom/prometheus).
set -euo pipefail
cd "$(dirname "$0")/.."

# Inside the repo, so Docker Desktop or Colima can mount it when promtool runs in a container.
work=$(mktemp -d "$PWD/.check-alerts.XXXXXX")
trap 'rm -rf "$work"' EXIT

helm template t charts/jupyterhub-dashboard -n jhub \
  --set metrics.prometheusRule.enabled=true \
  --set-json 'metrics.prometheusRule.alertLabels={"team":"rc"}' \
  --show-only templates/prometheusrule.yaml >"$work/rendered.yaml"

py=(python3)
if ! python3 -c 'import yaml' 2>/dev/null && command -v uv >/dev/null; then
  py=(uv run --quiet --with pyyaml python)
fi
"${py[@]}" - "$work/rendered.yaml" "$work/rules.yaml" <<'EOF'
import sys, yaml
rule = yaml.safe_load(open(sys.argv[1]))
yaml.safe_dump(rule["spec"], open(sys.argv[2], "w"), sort_keys=False)
EOF
cp charts/jupyterhub-dashboard/ci/alerts_test.yaml "$work/"

if command -v promtool >/dev/null; then
  promtool() { command promtool "$@"; }
else
  # mktemp -d is private to its owner; run the container as that owner.
  chmod 755 "$work"
  promtool() {
    docker run --rm --user "$(id -u):$(id -g)" -v "$work:/w" -w /w \
      --entrypoint promtool prom/prometheus:v3.5.0 "$@"
  }
fi
(cd "$work" && promtool check rules rules.yaml && promtool test rules alerts_test.yaml)

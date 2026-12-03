#!/usr/bin/env bash
# Create some users on the local dev hub and start servers for a few of them, so the
# dashboard has something to show.   dev/spawn-users.sh [number-of-servers]
set -euo pipefail
HUB=${HUB:-http://localhost:8080/hub/api}
TOKEN=dev-only-loadgen-token-do-not-use-in-production
N=${1:-5}
USERS=(ada alan grace linus margaret ken barbara dennis frances guido)

api() { curl -sS -H "Authorization: token $TOKEN" "$@"; }

names=$(printf '"%s",' "${USERS[@]}")
api -X POST "$HUB/users" -d "{\"usernames\": [${names%,}]}" >/dev/null || true

for u in "${USERS[@]:0:$N}"; do
  profile=standard
  [[ $u == grace || $u == ken ]] && profile=large
  echo "starting $u ($profile)"
  api -X POST "$HUB/users/$u/server" -d "{\"profile\": \"$profile\"}" -o /dev/null -w "  %{http_code}\n"
done

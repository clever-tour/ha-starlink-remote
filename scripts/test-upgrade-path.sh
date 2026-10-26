#!/usr/bin/env bash
# Reproduce the reported "other cloud integrations fail after a Starlink Remote
# update" scenario on the test instance.
#
#   1. snapshot the current state (entries, setup errors, relevant log lines)
#   2. install 1.10.2 from the public tag, restart, snapshot
#   3. install 1.10.4, restart, snapshot
#   4. print what changed
#
# usage: HA_URL=http://host:8123 HA_TOKEN=... ./scripts/test-upgrade-path.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${TARGET:-/Share/llm/starlink-client/custom_components/starlink_remote}"
: "${HA_URL:?set HA_URL}"
: "${HA_TOKEN:?set HA_TOKEN}"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT

api() { curl -sS -m 30 -H "Authorization: Bearer $HA_TOKEN" -H 'content-type: application/json' "$@"; }
wait_up() { for _ in $(seq 1 40); do api -o /dev/null -w '' "$HA_URL/api/" && return 0; sleep 3; done; return 1; }

snapshot() {
  local label="$1" out="$WORK/$label"
  mkdir -p "$out"
  api "$HA_URL/api/config/config_entries/entry" -o "$out/entries.json" || true
  api "$HA_URL/api/error_log" -o "$out/error.log" || true
  python3 - "$out/entries.json" >"$out/states.txt" <<'PY'
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except Exception:
    raise SystemExit
for entry in sorted(data, key=lambda e: e["domain"]):
    print(f'{entry["domain"]:32} {entry["state"]}')
PY
  grep -c "Bad status line" "$out/error.log" >"$out/bad_status_line.count" || true
  grep -E "Setup failed|will retry" "$out/error.log" | tail -20 >"$out/setup_failures.txt" || true
  echo "-- $label: $(grep -c 'retry' "$out/states.txt" || true) entries in retry, $(cat "$out/bad_status_line.count") 'Bad status line' lines"
}

install_version() {
  local tag="$1"
  rm -rf "$WORK/src" && mkdir -p "$WORK/src"
  curl -sSL "https://github.com/clever-tour/ha-starlink-remote/archive/refs/tags/$tag.tar.gz" | tar xz -C "$WORK/src" --strip-components=1
  rm -rf "$TARGET" && mkdir -p "$TARGET"
  cp -a "$WORK/src/custom_components/starlink_remote/." "$TARGET/"
  python3 -c "import json;print('installed', json.load(open('$TARGET/manifest.json'))['version'])"
  api -X POST "$HA_URL/api/services/homeassistant/restart" -d '{}' -o /dev/null || true
  sleep 15; wait_up || { echo "instance did not come back" >&2; return 1; }
  sleep 30
}

snapshot baseline
install_version v1.10.2 && snapshot v1.10.2
install_version v1.10.4 && snapshot v1.10.4

echo
echo "=== diff baseline -> v1.10.2 (entries that changed state) ==="
diff "$WORK/baseline/states.txt" "$WORK/v1.10.2/states.txt" || true
echo "=== diff baseline -> v1.10.4 ==="
diff "$WORK/baseline/states.txt" "$WORK/v1.10.4/states.txt" || true
echo "=== setup failures seen ==="
cat "$WORK"/*/setup_failures.txt | sort -u | tail -30

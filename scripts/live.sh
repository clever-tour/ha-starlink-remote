#!/usr/bin/env bash
# Run a live check against the test Home Assistant.
#
# The token is pulled from the key vault into the process environment only: it is
# never printed, never written to a file and never part of the repository.
# Override the entry name with NW_KEY_NAME (default: ${NW_KEY_NAME}) and the instance
# with HA_URL (default: http://homeassistant.local:8123).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

HA_URL="${HA_URL:-http://homeassistant.local:8123}"
NW_KEY_NAME="${NW_KEY_NAME:?set NW_KEY_NAME to the vault key holding the token}"
export HA_URL

if [ -z "${HA_TOKEN:-}" ]; then
  if ! command -v nw-keys >/dev/null 2>&1; then
    echo "nw-keys is not installed and HA_TOKEN is not set" >&2
    exit 2
  fi
  # The gateway re-signs TLS, so the CLI needs its own CA or insecure mode.
  if ! HA_TOKEN="$(NWKEYS_INSECURE="${NWKEYS_INSECURE:-1}" nw-keys get "$NW_KEY_NAME" 2>/dev/null)"; then
    echo "could not read '$NW_KEY_NAME' from the key vault" >&2
    exit 2
  fi
  export HA_TOKEN
fi

PYTHON="${ROOT}/.venv/bin/python"
[ -x "$PYTHON" ] || PYTHON="python3"
exec "$PYTHON" -m devtools.live "$@"

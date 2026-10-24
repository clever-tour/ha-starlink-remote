#!/usr/bin/env bash
# Run the GitHub validation actions without publishing anything.
#
#   offline (always)  devtools/validation/validate_repo.py: the hassfest and
#                     HACS rules, no network, no push.
#   docker  (optional) the *official* images both GitHub actions use:
#                       ghcr.io/home-assistant/hassfest
#                       ghcr.io/hacs/action:main
#                     run against release/ in a throwaway container. No tag, no
#                     release, no push - a failing run stays local.
#
# usage: ./scripts/validate.sh [dir] [offline|docker]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${1:-$ROOT/release}"
MODE="${2:-offline}"

"$ROOT/scripts/build-upload.sh" "$TARGET" >/dev/null

echo "== offline validation (hassfest + HACS rules) =="
python3 "$ROOT/devtools/validation/validate_repo.py" "$TARGET"
python3 "$ROOT/devtools/validation/scan_secrets.py" --root "$TARGET"

if [ "$MODE" != "docker" ]; then
  echo
  echo "Offline rules passed. Run './scripts/validate.sh release docker' to run"
  echo "the official action images too (needs Docker; still no push)."
  exit 0
fi

command -v docker >/dev/null 2>&1 || { echo "docker not available" >&2; exit 1; }

echo "== official hassfest image =="
docker run --rm -v "$TARGET":/github/workspace ghcr.io/home-assistant/hassfest

echo "== official HACS action image =="
docker run --rm \
  -e INPUT_CATEGORY=integration \
  -e INPUT_REPOSITORY="${GITHUB_REPOSITORY:-clever-tour/ha-starlink-remote}" \
  -e INPUT_COMMENT=false \
  -e INPUT_GITHUB_TOKEN="${GITHUB_TOKEN:-}" \
  -v "$TARGET":/github/workspace \
  ghcr.io/hacs/action:main

echo "All validation passed - nothing was pushed."

#!/usr/bin/env bash
# Build release/ : exactly the files that may be uploaded to GitHub.
#
# Only the paths in UPLOAD_PATHS are copied, so a new development file (tests,
# devtools, MEMORY, venv, caches) can never leak into the upload by accident -
# an ignore list cannot promise that.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-$ROOT/release}"

# What the binding needs inside Home Assistant, what HACS validates, what the
# README renders, and the two GitHub validation workflows. No test/CI tooling.
UPLOAD_PATHS=(
  custom_components
  docs/images
  .github/workflows/hacs.yml
  .github/workflows/hassfest.yml
  .gitignore
  hacs.json
  LICENSE
  README.md
)

cd "$ROOT"
rm -rf "$DEST"
mkdir -p "$DEST"

for path in "${UPLOAD_PATHS[@]}"; do
  [ -e "$path" ] || { echo "missing: $path" >&2; exit 1; }
  mkdir -p "$DEST/$(dirname "$path")"
  cp -a "$path" "$DEST/$path"
done

find "$DEST" \( -name '__pycache__' -o -name '*.pyc' -o -name '.DS_Store' \) -prune -exec rm -rf {} +
# Development-only files that live next to the component.
rm -f "$DEST/custom_components/starlink_remote/cookie.txt"
rm -f "$DEST/custom_components/starlink_remote/cookie.txt.example"
# brand/ is the HACS/HA location; the root copies are duplicates.
rm -f "$DEST/custom_components/starlink_remote/icon.png"
rm -f "$DEST/custom_components/starlink_remote/logo.png"

"$ROOT/scripts/verify-package.sh" "$DEST"
echo "upload package ready: $DEST"

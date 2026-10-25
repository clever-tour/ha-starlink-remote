#!/usr/bin/env bash
# Assert that a package directory contains the integration and nothing else.
set -euo pipefail

DEST="${1:?usage: verify-package.sh <dir>}"
fail=0

require() { [ -e "$DEST/$1" ] || { echo "missing in package: $1" >&2; fail=1; }; }
forbid() {
  found="$(find "$DEST" -name "$1" -print -quit)"
  [ -z "$found" ] || { echo "forbidden in package: ${found#$DEST/}" >&2; fail=1; }
}

require custom_components/starlink_remote/manifest.json
require custom_components/starlink_remote/__init__.py
require custom_components/starlink_remote/brand/icon.png
require custom_components/starlink_remote/brand/logo.png
require custom_components/starlink_remote/translations/en.json
require hacs.json
require README.md
require LICENSE
require docs/REFERENCE.md
require .github/workflows/hacs.yml
require .github/workflows/hassfest.yml

forbid '__pycache__'
forbid '*.pyc'
forbid 'cookie.txt'
forbid '*.har'
forbid '.storage'

for dir in tests devtools MEMORY release .venv .git; do
  [ ! -e "$DEST/$dir" ] || { echo "forbidden in package: $dir" >&2; fail=1; }
done

for f in pyproject.toml uv.lock .pre-commit-config.yaml .gitleaks.toml DEVELOPMENT.md docker-compose.dev.yml cookie.txt.example .github/workflows/tests.yml; do
  [ ! -e "$DEST/$f" ] || { echo "forbidden in package: $f" >&2; fail=1; }
done

# brand/ is the only icon location HACS/HA need.
[ ! -e "$DEST/custom_components/starlink_remote/icon.png" ] || { echo "duplicate root icon.png" >&2; fail=1; }

[ "$fail" -eq 0 ] && echo "package verified: $(find "$DEST" -type f | wc -l) files"
exit "$fail"

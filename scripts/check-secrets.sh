#!/usr/bin/env bash
# Credential gate: scan the working tree, the upload package and the whole git
# history for Starlink session material and generic credentials.
#
# gitleaks is used when installed; the built-in scanner runs either way, so the
# gate works on a fresh clone too.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

status=0
if command -v gitleaks >/dev/null 2>&1; then
  echo "== gitleaks (working tree) =="
  gitleaks detect --no-git --redact --config .gitleaks.toml --source . || status=1
  echo "== gitleaks (git history) =="
  gitleaks detect --redact --config .gitleaks.toml || status=1
else
  echo "gitleaks not installed - using the built-in scanner"
fi

echo "== built-in scanner (tree, package, history) =="
python3 devtools/validation/scan_secrets.py --root . || status=1
exit "$status"

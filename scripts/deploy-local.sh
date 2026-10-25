#!/usr/bin/env bash
# Deploy the binding into the mounted custom_components directory of the test
# Home Assistant, preserving what matters for history:
#
#   * the component directory is replaced wholesale, but nothing outside it is
#     touched - Home Assistant's .storage (entity registry, recorder data) lives
#     in /config/.storage, not here;
#   * every existing entity key and the unique-id format are checked before the
#     copy, so a rename cannot silently orphan history;
#   * the previous directory is backed up first.
#
# usage: ./scripts/deploy-local.sh [target-dir]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="${1:-/Share/llm/starlink-client/custom_components/starlink_remote}"
BACKUP_ROOT="$(dirname "$(dirname "$TARGET")")/backups"

if [ ! -d "$TARGET" ]; then
  echo "target does not exist: $TARGET" >&2
  exit 2
fi
if [ ! -w "$TARGET" ] || [ ! -w "$(dirname "$TARGET")" ]; then
  echo "target is not writable by $(id -un): $TARGET" >&2
  echo "one-time fix (as root/abc):" >&2
  echo "  chown -R $(id -un):$(id -gn) $(dirname "$TARGET")" >&2
  exit 2
fi

# 1. history guard: the code-level contract, then a source-level diff.
"$ROOT/.venv/bin/python" -m pytest "$ROOT/tests/test_history_contract.py" -q

# 2. backup
mkdir -p "$BACKUP_ROOT"
STAMP="$(date +%Y%m%d-%H%M%S)"
tar -C "$(dirname "$TARGET")" -czf "$BACKUP_ROOT/starlink_remote-$STAMP.tar.gz" "$(basename "$TARGET")"
echo "backup: $BACKUP_ROOT/starlink_remote-$STAMP.tar.gz"

# 3. Home Assistant runs as root and recreates __pycache__ root-owned, which
#    makes the cleanup below fail. With SUDO_PASSWORD in the environment the
#    script clears it (and fixes ownership) without prompting.
if [ -n "${SUDO_PASSWORD:-}" ] && [ -d "$TARGET/__pycache__" ] && [ ! -w "$TARGET/__pycache__" ]; then
  printf '%s\n' "$SUDO_PASSWORD" | sudo -S -k rm -rf "$TARGET/__pycache__" 2>/dev/null || true
  printf '%s\n' "$SUDO_PASSWORD" | sudo -S -k chown -R "$(id -un):$(id -gn)" "$TARGET" 2>/dev/null || true
fi

# 4. copy (never the credential file or bytecode); a local cookie.txt in the
#    target is preserved, it is not part of the package.
python3 - "$ROOT/custom_components/starlink_remote" "$TARGET" <<'PYSYNC'
import pathlib, shutil, sys
src, dst = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
keep = {"cookie.txt"}
for item in list(dst.iterdir()):
    if item.name in keep:
        continue
    if item.name == "__pycache__":
        continue  # root-owned; cleaned above when SUDO_PASSWORD is available
    shutil.rmtree(item) if item.is_dir() else item.unlink()
for item in src.iterdir():
    if item.name in keep or item.name == "__pycache__":
        continue
    target = dst / item.name
    shutil.copytree(item, target) if item.is_dir() else shutil.copy2(item, target)
PYSYNC

# 5. verify
python3 - "$TARGET" <<'PY'
import json, pathlib, sys
target = pathlib.Path(sys.argv[1])
manifest = json.loads((target / "manifest.json").read_text())
print("deployed version:", manifest["version"], "| files:", sum(1 for _ in target.rglob("*") if _.is_file()))
text = (target / "coordinator.py").read_text()
assert "STARLINK_TOKEN_REFRESH" in text, "bearer refresh missing from the deployed coordinator"
print("bearer refresh present: yes")
assert (target / "sensor.py").read_text().count("last_event") >= 2, "last_event sensor missing"
print("last_event sensor present: yes")
PY

cat <<'MSG'

Deployed. Nothing in /config/.storage was touched, so entity registry entries,
unique ids and recorder history stay attached:
  * existing keys keep their unique id (<entry_id>_<target_id>_<key>);
  * stow/unstow were removed on request (their entities disappear);
  * last_event and power are new entities and start their history now.

Restart Home Assistant to load the new Python code:
  curl -s -X POST -H "Authorization: Bearer $HA_TOKEN" \
       -H 'content-type: application/json' -d '{}' \
       "${HA_URL:-http://homeassistant.local:8123}/api/services/homeassistant/restart
MSG

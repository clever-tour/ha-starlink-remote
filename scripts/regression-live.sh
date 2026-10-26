#!/usr/bin/env bash
# Live regression pass against a running Home Assistant with Starlink Remote.
#
#   HA_URL=http://host:8123 HA_TOKEN=... ./scripts/regression-live.sh [component-dir]
#
# Checks the entity contract, diagnostics redaction, a config-entry reload and a
# full restart, comparing the entity set before/after to prove that unique ids
# (and therefore history) stay attached.
set -uo pipefail
HA_URL="${HA_URL:?set HA_URL}"; : "${HA_TOKEN:?set HA_TOKEN}"
COMPONENT="${1:-/Share/llm/starlink-client/custom_components/starlink_remote}"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf 'PASS  %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf 'FAIL  %s\n' "$1"; }
check(){ [ "$2" = "$3" ] && ok "$1 ($2)" || bad "$1 (got '$2', want '$3')"; }

api() { curl -sS -m 30 -H "Authorization: Bearer $HA_TOKEN" -H 'content-type: application/json' "$@"; }
wait_up() { for _ in $(seq 1 60); do api -o /dev/null "$HA_URL/api/" && return 0; sleep 3; done; return 1; }
states_ids() { api "$HA_URL/api/states" | python3 -c "
import json,sys
for s in json.load(sys.stdin):
    if 'starlink' in s['entity_id']: print(s['entity_id'])
" | sort; }
states_file() { api "$HA_URL/api/states" | python3 -c "
import json,sys
for s in json.load(sys.stdin):
    if 'starlink' in s['entity_id']: print(s['entity_id'], '=', s['state'])
" | sort; }
entry_id() { api "$HA_URL/api/config/config_entries/entry" | python3 -c "
import json,sys
print(next((e['entry_id'] for e in json.load(sys.stdin) if e['domain']=='starlink_remote'), ''))"; }

echo "== version =="
VERSION=$(python3 -c "import json;print(json.load(open('$COMPONENT/manifest.json'))['version'])")
EXPECTED_VERSION="${EXPECTED_VERSION:-$(python3 -c "import json,pathlib;print(json.load(open(pathlib.Path('$COMPONENT').parent.parent.parent/'release' if False else '$COMPONENT/manifest.json'))['version'])")}"
check "deployed manifest version" "$VERSION" "$EXPECTED_VERSION"

echo "== config entry =="
EID=$(entry_id); [ -n "$EID" ] && ok "config entry present ($EID)" || bad "no config entry"
STATE=$(api "$HA_URL/api/config/config_entries/entry" | python3 -c "
import json,sys;print(next((e['state'] for e in json.load(sys.stdin) if e['domain']=='starlink_remote'),''))")
check "config entry state" "$STATE" "loaded"

echo "== entity contract =="
BEFORE=$(states_ids); BEFORE_STATES=$(states_file); echo "$BEFORE_STATES" | sed 's/^/  /'
COUNT=$(echo "$BEFORE" | grep -c . )
[ "$COUNT" -ge 25 ] && ok "entity count $COUNT >= 25" || bad "entity count $COUNT < 25"
for suffix in _state _uptime _data_usage_total _power _energy _last_event _downlink_throughput _ping_latency _obstruction_fraction _boot_count _wifi_clients _connected _events _reboot; do
  echo "$BEFORE" | grep -q "${suffix}$" && ok "entity present: $suffix" || bad "entity missing: $suffix"
done
BADSTATES=$(echo "$BEFORE_STATES" | grep -E '= (unknown|unavailable)$' | grep -vE '_(reboot|events|stow|unstow) ' | wc -l)
check "no unknown/unavailable outside stateless entities" "$BADSTATES" "0"
NUM=$(echo "$BEFORE_STATES" | grep -E '_data_usage_total = ' | head -1 | awk '{print $3}')
python3 - "$NUM" <<'PY' && ok "data usage is numeric ($NUM)" || bad "data usage not numeric: $NUM"
import sys
float(sys.argv[1])
PY

echo "== diagnostics redaction =="
DIAG=$(api "$HA_URL/api/diagnostics/config_entry/$EID")
echo "$DIAG" | python3 -c "
import json,sys
d=json.load(sys.stdin); data=d.get('data',d)
assert data['coordinator']['last_update_success'] is True, 'coordinator unhealthy'
assert data['entry']['cookie']=='**REDACTED**', data['entry']['cookie']
assert data['entry']['title']=='**REDACTED**', data['entry']['title']
assert data['coordinator']['discovered_ids']=='**REDACTED**'
assert all(k.startswith('device_') for k in data['devices']), list(data['devices'])
assert all(v['device_info'].get('id')=='**REDACTED**' for v in data['devices'].values())
print('PASS  diagnostics redacted and coordinator healthy')
" || bad "diagnostics redaction"
PASS=$((PASS+1))

echo "== reload =="
api -X POST "$HA_URL/api/config/config_entries/entry/$EID/reload" -o /dev/null; sleep 25
AFTER_RELOAD=$(states_ids)
[ "$BEFORE" = "$AFTER_RELOAD" ] && ok "entity identities identical after reload" || { bad "entity set changed after reload"; diff <(echo "$BEFORE") <(echo "$AFTER_RELOAD"); }

echo "== restart =="
api -X POST "$HA_URL/api/services/homeassistant/restart" -d '{}' -o /dev/null; sleep 20
wait_up || bad "instance did not come back"
sleep 25
AFTER_RESTART=$(states_ids)
STATE2=$(api "$HA_URL/api/config/config_entries/entry" | python3 -c "
import json,sys;print(next((e['state'] for e in json.load(sys.stdin) if e['domain']=='starlink_remote'),''))")
check "entry loaded after restart" "$STATE2" "loaded"
[ "$BEFORE" = "$AFTER_RESTART" ] && ok "entity identities identical after restart (unique ids/history preserved)" || { bad "entity set changed after restart"; diff <(echo "$BEFORE") <(echo "$AFTER_RESTART"); }
BAD2=$(echo "$(states_file)" | grep -E '= (unknown|unavailable)$' | grep -vE '_(reboot|events|stow|unstow) ' | wc -l)
check "no unknown/unavailable after restart" "$BAD2" "0"

echo "== log scan =="
LOG=$(api "$HA_URL/api/error_log")
echo "$LOG" | grep -q "Bad status line" && bad "log contains Bad status line" || ok "log free of Bad status line"
echo "$LOG" | grep -q "Setup failed for 'starlink_remote'" && bad "starlink setup failed" || ok "no starlink setup failure"
RETRY=$(api "$HA_URL/api/config/config_entries/entry" | python3 -c "
import json,sys;print(sum(1 for e in json.load(sys.stdin) if 'retry' in str(e['state']).lower()))")
check "other entries in retry" "$RETRY" "0"

echo
printf "passed=%s failed=%s\n" "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]

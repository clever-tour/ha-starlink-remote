#!/usr/bin/env python3
"""End-to-end functional test of the binding on a live Home Assistant.

Covers: entity contract and values, data freshness across polls, diagnostics
redaction, the invalid-cookie path of the config flow, the options flow
(keep-cookie), a config-entry reload and a full restart with stable entity
identities, and a clean log.

    HA_URL=... HA_TOKEN=... ./scripts/functional-test-live.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

HA_URL = os.environ["HA_URL"].rstrip("/")
TOKEN = os.environ["HA_TOKEN"]
DOMAIN = "starlink_remote"
PASS = FAIL = 0


def call(method: str, path: str, payload: dict | None = None, timeout: int = 40):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{HA_URL}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            if "json" not in resp.headers.get("content-type", ""):
                return resp.status, body.decode(errors="replace")
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as err:
        body = err.read()
        try:
            return err.code, json.loads(body)
        except ValueError:
            return err.code, None


def ok(name: str, detail: str = "") -> None:
    global PASS
    PASS += 1
    print(f"PASS  {name}{(' — ' + detail) if detail else ''}")


def bad(name: str, detail: str = "") -> None:
    global FAIL
    FAIL += 1
    print(f"FAIL  {name}{(' — ' + detail) if detail else ''}")


def check(name: str, condition: bool, detail: str = "") -> None:
    ok(name, detail) if condition else bad(name, detail)


def states() -> dict[str, dict]:
    _, data = call("GET", "/api/states")
    return {s["entity_id"]: s for s in data if "starlink" in s["entity_id"]}


def entries() -> list[dict]:
    _, data = call("GET", "/api/config/config_entries/entry")
    return [e for e in data if e["domain"] == DOMAIN]


def drive_flow(kind: str, handler: str, entry_id: str | None, user_input: dict | None):
    """Start a config/options flow and follow progress until it settles."""
    path = "/api/config/config_entries/flow"
    payload = {"handler": handler}
    if kind == "options":
        # The options flow index takes the entry id as its "handler".
        path = "/api/config/config_entries/options/flow"
        payload = {"handler": entry_id}
    status, body = call("POST", path, payload)
    if status >= 400 or not body:
        return body or {}
    flow_id = body.get("flow_id")
    submitted = False
    for _ in range(40):
        kind_now = body.get("type")
        if kind_now in ("create_entry", "abort"):
            break
        if kind_now == "form":
            if not submitted and user_input is not None:
                step = user_input
                submitted = True
            else:
                return body  # a re-rendered form (failure) is the result
        else:
            step = {}
        status, body = call("POST", f"{path}/{flow_id}", step)
        if status >= 400:
            return body or {}
        time.sleep(0.4)
    return body


def main() -> int:
    print("== baseline ==")
    entry_list = entries()
    check("config entry present", len(entry_list) == 1, f"{len(entry_list)} entry")
    if not entry_list:
        return 1
    entry = entry_list[0]
    check("entry loaded", entry["state"] == "loaded", entry["state"])
    entry_id = entry["entry_id"]

    before = states()
    check("entity count", len(before) == 27, str(len(before)))
    for suffix in ("_state", "_uptime", "_data_usage_total", "_power", "_energy",
                   "_last_event", "_wifi_clients", "_connected", "_events", "_reboot"):
        check(f"entity {suffix}", any(e.endswith(suffix) for e in before))
    bad_states = [
        e for e, s in before.items()
        if s["state"] in ("unknown", "unavailable")
        and not e.endswith(("_reboot", "_events", "_stow", "_unstow"))
    ]
    check("no unexpected unknown/unavailable", not bad_states, ", ".join(bad_states))

    print("== diagnostics ==")
    _, payload = call("GET", f"/api/diagnostics/config_entry/{entry_id}")
    data = (payload or {}).get("data", payload or {})
    check("coordinator healthy", data.get("coordinator", {}).get("last_update_success") is True)
    check("cookie redacted", data.get("entry", {}).get("cookie") == "**REDACTED**")
    check("title redacted", data.get("entry", {}).get("title") == "**REDACTED**")
    check("hardware ids redacted", data.get("coordinator", {}).get("discovered_ids") == "**REDACTED**")
    check("device keys anonymised", all(k.startswith("device_") for k in data.get("devices", {})))

    print("== data freshness (70 s) ==")
    first = states()
    time.sleep(70)
    second = states()

    def value(snap, suffix_zero, suffix):
        return next((float(s["state"]) for e, s in snap.items() if e.endswith(suffix)), None)

    e1 = next((float(s["state"]) for e, s in first.items() if e.endswith("_energy")), 0.0)
    e2 = next((float(s["state"]) for e, s in second.items() if e.endswith("_energy")), 0.0)
    check("energy does not decrease", e2 >= e1, f"{e1} -> {e2}")
    u1 = next((float(s["state"]) for e, s in first.items() if "_dish_" in e and e.endswith("_uptime")), 0.0)
    u2 = next((float(s["state"]) for e, s in second.items() if "_dish_" in e and e.endswith("_uptime")), 0.0)
    check("uptime advanced", u2 > u1, f"{u1} -> {u2}")
    d1 = next((float(s["state"]) for e, s in first.items() if e.endswith("_data_usage_total")), 0.0)
    d2 = next((float(s["state"]) for e, s in second.items() if e.endswith("_data_usage_total")), 0.0)
    check("data usage does not decrease", d2 >= d1, f"{d1} -> {d2}")

    print("== config flow: invalid cookie ==")
    count_before = len(entries())
    result = drive_flow("config", DOMAIN, None,
                        {"cookie": "Starlink.Com.Sso=invalid; starlink.com.account_number=9999999"})
    check("invalid cookie refused", bool(result.get("errors")), str(result.get("errors")))
    check("failure is an auth/connection error, not a schema error",
          "base" in (result.get("errors") or {}), str(result.get("errors")))
    check("no entry created on failure", len(entries()) == count_before)

    print("== options flow: keep stored cookie ==")
    result = drive_flow("options", DOMAIN, entry_id, {"cookie": ""})
    check("options flow completes", result.get("type") == "create_entry", str(result.get("type")))
    check("still exactly one entry", len(entries()) == 1)

    print("== config flow: second entry for the same account ==")
    cookie = os.environ.get("STARLINK_COOKIE", "")
    if not cookie:
        print("SKIP  no STARLINK_COOKIE supplied")
    else:
        result = drive_flow("config", DOMAIN, None, {"cookie": cookie})
        ok_entry = result.get("type") == "create_entry"
        check("second entry created", ok_entry, str(result.get("type")))
        if ok_entry:
            check("two entries for the account", len(entries()) == 2, str(len(entries())))
            twice = states()
            check("entities doubled for the second entry", len(twice) == 2 * len(before), str(len(twice)))
            new_id = next(e["entry_id"] for e in entries() if e["entry_id"] != entry_id)
            call("DELETE", f"/api/config/config_entries/entry/{new_id}")
            time.sleep(10)
            check("second entry removed", len(entries()) == 1, str(len(entries())))
            check("entity set back to the first entry", set(states()) == set(before))

    print("== reload ==")
    call("POST", f"/api/config/config_entries/entry/{entry_id}/reload")
    time.sleep(25)
    after_reload = states()
    check("entity identities stable after reload", set(after_reload) == set(before))
    check("entry loaded after reload", entries()[0]["state"] == "loaded", entries()[0]["state"])

    print("== restart ==")
    call("POST", "/api/services/homeassistant/restart", {})
    time.sleep(20)
    for _ in range(40):
        status, _ = call("GET", "/api/")
        if status == 200:
            break
        time.sleep(3)
    time.sleep(25)
    after_restart = states()
    check("entry loaded after restart", entries()[0]["state"] == "loaded", entries()[0]["state"])
    check("entity identities stable after restart", set(after_restart) == set(before))
    check("no unexpected unknown/unavailable after restart",
          not [e for e, s in after_restart.items()
               if s["state"] in ("unknown", "unavailable")
               and not e.endswith(("_reboot", "_events", "_stow", "_unstow"))])

    print("== log ==")
    _, log = call("GET", "/api/error_log")
    text = log if isinstance(log, str) else json.dumps(log)
    check("no Bad status line", "Bad status line" not in text)
    check("no starlink setup failure", "Setup failed for 'starlink_remote'" not in text)
    check("no starlink traceback", "starlink_remote" not in text or "Traceback" not in text)
    retry = [e for e in call("GET", "/api/config/config_entries/entry")[1]
             if "retry" in str(e["state"]).lower()]
    check("no entries in retry", not retry, str([e["domain"] for e in retry]))

    print(f"\npassed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

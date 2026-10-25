"""Live checks against a homeassistant instance: ``python -m devtools.live``.

Run it through ``scripts/live.sh`` (or ``make live-check``): that wrapper
resolves the token from the key vault into the environment, so nothing is read
from disk and nothing is written back.

Commands:
  status        auth + instance info + integration entries (default)
  states        the integration's entities and their values
  diagnostics   download diagnostics, prove the cookie is redacted
  reload        reload the integration entry
  cookie        push a fresh cookie from the key vault into the config flow
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from typing import Any

from .ha_client import HaClient, HaError

DOMAIN = "starlink_remote"
DEFAULT_URL = "http://homeassistant.local:8123"


def _client(args: argparse.Namespace) -> HaClient:
    """Build a client from the environment, never from a file."""
    url = args.url or os.environ.get("HA_URL") or DEFAULT_URL
    token = os.environ.get("HA_TOKEN") or ""
    if not token:
        raise SystemExit(
            "HA_TOKEN is not set. Use scripts/live.sh (it resolves the token "
            "from the key vault) or export it yourself."
        )
    return HaClient(url, token)


def _print(value: Any) -> None:
    """Print JSON in a stable, readable shape."""
    print(json.dumps(value, indent=2, sort_keys=False, default=str))


def cmd_status(args: argparse.Namespace) -> int:
    """Verify the token and describe the instance and its entries."""
    client = _client(args)
    status = client.api_status()
    config = client.config()
    print(f"auth          : {status.get('message', 'ok')}")
    print(f"instance      : {config.get('location_name')} (HA {config.get('version')})")
    print(f"url           : {client.base_url}")
    print(f"time zone     : {config.get('time_zone')}")

    entries = client.entries_for(DOMAIN)
    print(f"entries       : {len(entries)}")
    for entry in entries:
        print(
            f"  - {entry.get('title')!r} state={entry.get('state')} "
            f"id={entry.get('entry_id')}"
        )
    if not entries:
        print("  (no Starlink Remote entry yet - add one, or run `live.sh cookie`)")

    states = client.starlink_states(DOMAIN)
    print(f"entities      : {len(states)}")
    return 0


def cmd_states(args: argparse.Namespace) -> int:
    """Print the integration's entities, optionally filtered by suffix."""
    client = _client(args)
    states = client.starlink_states(DOMAIN)
    if args.filter:
        states = [state for state in states if args.filter in state["entity_id"]]
    if not states:
        print("no matching entities")
        return 1
    for state in sorted(states, key=lambda item: item["entity_id"]):
        print(f"{state['entity_id']:<58} {state.get('state')}")
    return 0


def cmd_features(args: argparse.Namespace) -> int:
    """Compare the running instance against the feature contract."""
    client = _client(args)
    entries = client.entries_for(DOMAIN)
    if not entries:
        print("no Starlink Remote config entry on this instance")
        print("(the contract is in FEATURES.md; `make live-features --strict` once installed)")
        return 0

    from devtools.features import load_snapshot

    snapshot = load_snapshot()
    states = client.starlink_states(DOMAIN)

    def key_of(entity_id: str) -> tuple[str, str] | None:
        platform = entity_id.split(".", 1)[0]
        matches = sorted(
            (
                item
                for item in snapshot["entities"]
                if item["platform"] == platform and entity_id.endswith(f"_{item['key']}")
            ),
            key=lambda item: len(item["key"]),
            reverse=True,
        )
        return (platform, matches[0]["key"]) if matches else None

    seen: dict[tuple[str, str], int] = {}
    unknown: list[str] = []
    extras: list[str] = []
    for state in states:
        key = key_of(state["entity_id"])
        if key is None:
            extras.append(state["entity_id"])
            continue
        seen[key] = seen.get(key, 0) + 1
        if state["entity_id"].split(".", 1)[0] in ("sensor", "binary_sensor") and state["state"] in (
            "unknown",
            "unavailable",
        ):
            unknown.append(f"{state['entity_id']}={state['state']}")

    expected = {
        (item["platform"], item["key"])
        for item in snapshot["entities"]
        if item["dev_types"] != ["global"]
    }
    missing = sorted(expected - set(seen))
    optional = {
        (item["platform"], item["key"])
        for item in snapshot["entities"]
        if item["dev_types"] == ["global"]
    }
    missing_optional = sorted(optional - set(seen))

    print(f"entry          : {entries[0].get('title')} ({entries[0].get('state')})")
    print(f"entities       : {len(states)}")
    print(f"missing        : {len(missing)}")
    for platform, key in missing:
        print(f"  - {platform}.{key}")
    if missing_optional:
        print(f"missing global : {[f'{p}.{k}' for p, k in missing_optional]}")
    print(f"unexpected     : {len(extras)}")
    for entity_id in extras:
        print(f"  - {entity_id}")
    print(f"unknown        : {len(unknown)}")
    for item in unknown:
        print(f"  - {item}")

    if args.strict and (missing or extras or unknown):
        return 1
    return 0


def cmd_diagnostics(args: argparse.Namespace) -> int:
    """Download diagnostics and prove the credential is not in them."""
    client = _client(args)
    entries = client.entries_for(DOMAIN)
    if not entries:
        print("no Starlink Remote config entry")
        return 1
    entry_id = args.entry_id or entries[0]["entry_id"]
    payload = client.diagnostics(entry_id)
    # Home Assistant wraps integration diagnostics: {"data": {...}, ...}
    diagnostics = payload.get("data", payload)
    dumped = json.dumps(diagnostics)

    cookie = str(diagnostics.get("entry", {}).get("cookie"))
    leaks = [
        marker
        for marker in ("Starlink.Com.Sso", "Starlink.Com.Access")
        if marker in dumped
    ]
    print(f"entry          : {entry_id}")
    print(f"coordinator ok : {diagnostics.get('coordinator', {}).get('last_update_success')}")
    print(f"devices        : {len(diagnostics.get('devices', {}))}")
    print(f"data usage GB  : {diagnostics.get('data_usage', {}).get('total_gb')}")
    print(f"cookie field   : {cookie}")
    if leaks:
        print(f"LEAK: diagnostics contain {leaks}")
        return 1
    print("cookie redacted: yes")
    return 0


def cmd_reload(args: argparse.Namespace) -> int:
    """Reload the config entry (works for options/cookie changes too)."""
    client = _client(args)
    entries = client.entries_for(DOMAIN)
    if not entries:
        print("no Starlink Remote config entry")
        return 1
    entry_id = args.entry_id or entries[0]["entry_id"]
    status, body = client.post(f"/api/config/config_entries/entry/{entry_id}/reload")
    print(f"reload         : HTTP {status}")
    if status >= 400:
        print(json.dumps(body, default=str)[:400])
        return 1
    return 0


def _run_flow(client: HaClient, handler: str, user_input: dict[str, Any] | None) -> int:
    """Start a config flow, submit one step and follow progress to the end.

    Only the step that asked for input is submitted once; a re-rendered form
    (a failure) is reported, never re-submitted, or the dialog would show a
    schema error instead of the reason the check failed.
    """
    status, body = client.post(
        "/api/config/config_entries/flow",
        {"handler": handler, "show_advanced_options": False},
    )
    if status >= 400:
        print(f"flow start     : HTTP {status} {body}")
        return 1
    flow_id = body.get("flow_id")
    print(f"flow           : {flow_id} ({body.get('type')})")

    submitted = False
    for _ in range(60):
        kind = body.get("type")
        if kind in ("create_entry", "abort"):
            break

        if kind == "form" and not submitted and user_input is not None:
            payload: dict[str, Any] = user_input
            submitted = True
        elif kind == "progress" or (kind == "form" and body.get("step_id") == "confirm"):
            payload = {}
        else:
            return _report_form(body)

        status, body = client.post(
            f"/api/config/config_entries/flow/{flow_id}", payload
        )
        if status >= 400:
            print(f"flow step      : HTTP {status} {body}")
            return 1
        print(f"flow step      : {body.get('type')} {body.get('step_id') or ''}".rstrip())
        time.sleep(0.4)

    if body.get("type") == "create_entry":
        print(f"created entry  : {body.get('title')}")
        return 0
    if body.get("type") == "abort":
        print(f"flow aborted   : {body.get('reason')}")
        return 1
    print("flow did not finish")
    return 1


def _report_form(body: dict[str, Any]) -> int:
    """Print why a dialog stopped on a form, without the credential."""
    errors = body.get("errors") or {}
    print(f"stopped on     : {body.get('step_id')} form, errors={errors}")
    log = (body.get("description_placeholders") or {}).get("log")
    if log:
        for line in str(log).splitlines():
            if line.strip():
                print(f"  {line}")
    return 1


def cmd_cookie(args: argparse.Namespace) -> int:
    """Push a fresh browser cookie from the key vault into the config flow."""
    client = _client(args)
    cookie = os.environ.get("STARLINK_COOKIE") or ""
    if not cookie:
        key = args.cookie_key
        try:
            cookie = subprocess.run(
                ["nw-keys", "get", key],
                capture_output=True,
                text=True,
                check=True,
                env={**os.environ, "NWKEYS_INSECURE": os.environ.get("NWKEYS_INSECURE", "1")},
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            cookie = ""
    if not cookie:
        print(
            f"no cookie: put one in the key vault as {args.cookie_key!r} "
            "(nw-keys new/put) and run this again"
        )
        return 1
    if "=" not in cookie:
        print(f"the value in {args.cookie_key!r} does not look like a cookie string")
        return 1
    return _run_flow(client, DOMAIN, {"cookie": cookie})


def main(argv: list[str] | None = None) -> int:
    """Parse the command and run it."""
    parser = argparse.ArgumentParser(prog="python -m devtools.live", description=__doc__)
    parser.add_argument("--url", help=f"Home Assistant URL (default {DEFAULT_URL})")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("status", help="auth + instance + entries").set_defaults(func=cmd_status)

    states = sub.add_parser("states", help="integration entities")
    states.add_argument("filter", nargs="?", help="only entity ids containing this")
    states.set_defaults(func=cmd_states)

    features = sub.add_parser("features", help="compare the instance against the feature contract")
    features.add_argument("--strict", action="store_true", help="fail on missing/unknown/extra entities")
    features.set_defaults(func=cmd_features)

    diagnostics = sub.add_parser("diagnostics", help="download and check diagnostics")
    diagnostics.add_argument("entry_id", nargs="?")
    diagnostics.set_defaults(func=cmd_diagnostics)

    reload_cmd = sub.add_parser("reload", help="reload the config entry")
    reload_cmd.add_argument("entry_id", nargs="?")
    reload_cmd.set_defaults(func=cmd_reload)

    cookie = sub.add_parser("cookie", help="add the integration with a cookie from the key vault")
    cookie.add_argument("--cookie-key", default=os.environ.get("STARLINK_COOKIE_KEY", "starlink_cookie"))
    cookie.set_defaults(func=cmd_cookie)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        args.func = cmd_status
    try:
        return args.func(args)
    except HaError as err:
        print(f"error: {err}")
        return 2


if __name__ == "__main__":
    sys.exit(main())

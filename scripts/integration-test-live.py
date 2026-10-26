#!/usr/bin/env python3
"""Registry-level integration test against a live Home Assistant.

Uses Home Assistant's websocket API to inspect the entity and device registries,
the repair issue registry and the statistics metadata - things the REST states
endpoint cannot show. Read-only: no service is called and no Starlink command is
sent.

    HA_URL=... HA_TOKEN=... ./scripts/integration-test-live.py
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import sys
import urllib.request

import websockets

HA_URL = os.environ["HA_URL"].rstrip("/")
TOKEN = os.environ["HA_TOKEN"]
WS_URL = HA_URL.replace("https://", "wss://").replace("http://", "ws://") + "/api/websocket"
DOMAIN = "starlink_remote"
PASS = FAIL = 0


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


class WS:
    """Minimal Home Assistant websocket client."""

    def __init__(self) -> None:
        self.ids = itertools.count(1)
        self.ws = None

    async def __aenter__(self) -> WS:
        self.ws = await websockets.connect(WS_URL, max_size=2**24)
        hello = json.loads(await self.ws.recv())
        assert hello["type"] == "auth_required", hello
        await self.ws.send(json.dumps({"type": "auth", "access_token": TOKEN}))
        auth = json.loads(await self.ws.recv())
        assert auth["type"] == "auth_ok", auth
        return self

    async def __aexit__(self, *exc) -> None:
        await self.ws.close()

    async def cmd(self, kind: str, **payload):
        msg_id = next(self.ids)
        await self.ws.send(json.dumps({"id": msg_id, "type": kind, **payload}))
        while True:
            message = json.loads(await self.ws.recv())
            if message.get("id") == msg_id:
                return message


def rest(path: str):
    req = urllib.request.Request(f"{HA_URL}{path}", headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        return json.load(resp)


async def main() -> int:
    async with WS() as ws:
        entries = await ws.cmd("config_entries/get")
        entry = next(e for e in entries["result"] if e["domain"] == DOMAIN)
        entry_id = entry["entry_id"]

        print("== entity registry ==")
        ents = [e for e in (await ws.cmd("config/entity_registry/list"))["result"]
                if e["platform"] == DOMAIN]
        check("registry has 27 entities", len(ents) == 27, str(len(ents)))
        check("all unique ids scoped to the entry",
              all(e["unique_id"].startswith(f"{entry_id}_") for e in ents))
        check("no entity disabled", all(e["disabled_by"] is None for e in ents))
        check("no entity hidden", all(e["hidden_by"] is None for e in ents))
        categories = {e["entity_category"] for e in ents}
        check("diagnostic category used", "diagnostic" in categories, str(sorted(categories, key=str)))
        unique_ids = [e["unique_id"] for e in ents]
        for key in ("state", "uptime", "data_usage_total", "power", "energy",
                    "last_event", "wifi_clients", "connected", "events", "reboot"):
            check(f"registry key {key}", any(u.endswith("_" + key) for u in unique_ids))

        print("== device registry ==")
        devices = [d for d in (await ws.cmd("config/device_registry/list"))["result"]
                   if any(i[0] == DOMAIN for i in d["identifiers"])]
        check("two devices registered", len(devices) == 2, str(len(devices)))
        check("devices scoped to the entry",
              all(any(i[0] == DOMAIN and i[1].startswith(f"{entry_id}_") for i in d["identifiers"])
                  for d in devices))
        check("manufacturer is SpaceX", all(d.get("manufacturer") == "SpaceX" for d in devices))
        check("models reported", all(d.get("model") for d in devices),
              ", ".join(str(d.get("model")) for d in devices))
        check("software versions reported", all(d.get("sw_version") for d in devices))
        check("account link set", all(d.get("configuration_url") for d in devices))

        print("== repairs ==")
        issues = (await ws.cmd("repairs/list_issues"))["result"]["issues"]
        mine = [i for i in issues if i["domain"] == DOMAIN]
        check("no starlink repair issues", not mine, str([i["issue_id"] for i in mine]))
        check("repairs registry reachable", isinstance(issues, list), f"{len(issues)} other issue(s)")

        print("== config entry ==")
        check("entry supports options", entry.get("supports_options") is True)
        check("single entry", len([e for e in entries["result"] if e["domain"] == DOMAIN]) == 1)
        check("entry source is user", entry.get("source") == "user", str(entry.get("source")))
        check("options empty", not entry.get("options"), str(entry.get("options")))

        print("== statistics ==")
        meta = await ws.cmd("recorder/list_statistic_ids", statistic_type="sum")
        ids = {m["statistic_id"] for m in meta.get("result", [])}
        energy = [i for i in ids if i.endswith("_energy")]
        usage = [i for i in ids if i.endswith("_data_usage_total")]
        check("energy participates in statistics", bool(energy), str(energy))
        check("data usage participates in statistics", bool(usage), str(usage))

    print("== attributes contract ==")
    states = {s["entity_id"]: s for s in rest("/api/states") if DOMAIN[:8] in s["entity_id"]}
    for suffix, unit, device_class in (
        ("_downlink_throughput", "Mbit/s", "data_rate"),
        ("_ping_latency", "ms", "duration"),
        ("_power", "W", "power"),
        ("_energy", "kWh", "energy"),
        ("_data_usage_total", "GB", "data_size"),
    ):
        state = next((s for e, s in states.items() if e.endswith(suffix)), None)
        check(f"{suffix} unit", state is not None and state["attributes"].get("unit_of_measurement") == unit,
              str(state and state["attributes"].get("unit_of_measurement")))
        check(f"{suffix} device_class",
              state is not None and state["attributes"].get("device_class") == device_class,
              str(state and state["attributes"].get("device_class")))
    events = next((s for e, s in states.items()
                   if e.startswith("event.") and e.endswith("_events")), None)
    check("event entity declares alert type",
          events is not None and "alert" in events["attributes"].get("event_types", []))
    dish_state = next((s for e, s in states.items() if "_dish_" in e and e.endswith("_state")), None)
    check("dish state connected", dish_state is not None and dish_state["state"] == "CONNECTED",
          str(dish_state and dish_state["state"]))
    alerts = next((s for s in states.values() if s["entity_id"].endswith("_state")), None)
    check("no active dish alerts", (alerts is None) or not (alerts["attributes"].get("alerts")),
          str(alerts and alerts["attributes"].get("alerts")))

    print(f"\npassed={PASS} failed={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""Build the feature inventory from the integration's modules."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

SNAPSHOT = Path(__file__).resolve().parent / "snapshot.json"

#: Entity attributes that make up a sensor's contract. `None` means "not set".
ENTITY_FIELDS = ("unit", "device_class", "state_class", "entity_category")

#: Event types and what they mean. Kept next to the inventory so FEATURES.md
#: and the contract test describe the same thing.
EVENT_MEANINGS = {
    "rebooted": "boot counter increased, or uptime went backwards",
    "state_changed": "the CONNECTED/disablement state changed",
    "searching": "a searching outage appeared in the dish history",
    "obstructed": "an obstruction outage appeared in the dish history",
    "outage": "any other outage cause",
    "alert": "a thermal/hardware/account alert turned on",
    "update_state_changed": "software update state transition (router failures land here)",
    "clients_changed": "Wi-Fi client count changed",
}

#: Mock scenarios and what they exercise.
SCENARIOS = {
    "healthy": "steady state: every entity has a value",
    "expired": "session refused: repair issue + notification paths",
    "no_service_lines": "authenticated account without service lines: hardware still found via the portal page",
    "server_error": "upstream 5xx on the APIs: devices known, values unavailable",
    "disabled": "non-OKAY disablement code surfaced as the state",
    "bypassed_router": "router in bypass mode: zero clients, flag set",
    "zero_usage_total": "billing cycle total 0 with per-day usage fallback",
    "usage_fallback_telemetry": "aggregate refuses the account: telemetry byte counters used",
    "usage_fallback_export": "aggregate refuses the account: data-block CSV used",
    "multi_service_line": "two service lines: usage summed across both",
    "expired_access_cookie": "access cookie expired: bearer token minted and retried",
    "router_power": "router reports PoE power draw (non-bypassed kit)",
    "degraded": "outages, alerts and poor link figures",
}

#: What each scenario must expose: the full entity set, or none at all.
#: A scenario without a session has no hardware, and must not leave partial
#: entities behind either.
SCENARIO_EXPECTATIONS = {
    "healthy": "full",
    "expired": "none",
    "no_service_lines": "full",
    "server_error": "full",
    "disabled": "full",
    "bypassed_router": "full",
    "zero_usage_total": "full",
    "usage_fallback_telemetry": "full",
    "usage_fallback_export": "full",
    "multi_service_line": "full",
    "expired_access_cookie": "full",
    "router_power": "full",
    "degraded": "full",
}

#: Flows and the sections of strings.json that describe them.
FLOW_SECTIONS = {
    "config": "config",
    "options": "options",
    "repair": "issues.session_expired.fix_flow",
}


def _desc(platform: str, description: Any) -> dict[str, Any]:
    """Normalise one entity description into a comparable dict."""
    return {
        "platform": platform,
        "key": description.key,
        "translation_key": getattr(description, "translation_key", None) or description.key,
        "dev_types": sorted(description.dev_types),
        "unit": getattr(description, "native_unit_of_measurement", None) or None,
        "device_class": str(getattr(description, "device_class", None) or "") or None,
        "state_class": str(getattr(description, "state_class", None) or "") or None,
        "entity_category": str(getattr(description, "entity_category", None) or "") or None,
        "icon": getattr(description, "icon", None),
        "optional": bool(getattr(description, "optional", False)),
    }


def collect() -> dict[str, Any]:
    """Return the current feature inventory."""
    from custom_components.starlink_remote import binary_sensor, button, event, sensor

    entities = [_desc("sensor", item) for item in sensor.SENSOR_DESCRIPTIONS]
    entities += [_desc("binary_sensor", item) for item in binary_sensor.BINARY_SENSORS]
    entities += [_desc("event", item) for item in event.EVENT_DESCRIPTIONS]
    entities += [_desc("button", item) for item in button.BUTTONS]

    # The restart button is the only command the binding sends.
    buttons = [
        {
            "key": item.key,
            "dev_types": sorted(item.dev_types),
            "request_field": item.request_field,
            "request_type": type(item.request_factory()).__name__,
        }
        for item in button.BUTTONS
    ]

    return {
        "entities": sorted(entities, key=lambda item: (item["platform"], item["key"])),
        "buttons": sorted(buttons, key=lambda item: item["key"]),
        "event_types": sorted(event.EVENT_TYPES),
        "event_meanings": EVENT_MEANINGS,
        "flows": flow_steps(),
        "storage": {
            "dir": "starlink-remote-cookie-storage",
            "files": ["cookie.txt", "history_persistence.json"],
        },
        "diagnostics_keys": ["entry", "coordinator", "data_usage", "devices"],
        "scenarios": SCENARIOS,
        "scenario_expectations": SCENARIO_EXPECTATIONS,
    }


def flow_steps() -> dict[str, list[str]]:
    """Return the implemented step of every flow."""
    from custom_components.starlink_remote.config_flow import (
        StarlinkConfigFlow,
        StarlinkOptionsFlowHandler,
    )
    from custom_components.starlink_remote.repairs import StarlinkSessionExpiredRepairFlow

    handlers = {
        "config": StarlinkConfigFlow,
        "options": StarlinkOptionsFlowHandler,
        "repair": StarlinkSessionExpiredRepairFlow,
    }
    steps: dict[str, list[str]] = {}
    for name, handler in handlers.items():
        found: set[str] = set()
        # Only the classes this integration defines: the Home Assistant base
        # classes bring discovery steps (dhcp, mqtt, ...) that are not features
        # of this binding.
        for klass in handler.__mro__:
            if klass.__module__.startswith("homeassistant."):
                continue
            found.update(
                attribute.removeprefix("async_step_")
                for attribute in vars(klass)
                if attribute.startswith("async_step_")
            )
        steps[name] = sorted(found)
    return steps


def load_snapshot() -> dict[str, Any]:
    """Return the committed snapshot."""
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def write_snapshot(inventory: dict[str, Any] | None = None) -> Path:
    """Write the snapshot and return its path."""
    payload = inventory or collect()
    SNAPSHOT.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return SNAPSHOT


def diff(old: dict[str, Any], new: dict[str, Any]) -> dict[str, list[str]]:
    """Return the human-readable differences between two inventories."""
    changes: dict[str, list[str]] = {"added": [], "removed": [], "changed": []}

    def index(entities: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        return {f"{item['platform']}.{item['key']}": item for item in entities}

    before, after = index(old.get("entities", [])), index(new.get("entities", []))
    changes["added"] += [f"entity {name}" for name in sorted(set(after) - set(before))]
    changes["removed"] += [f"entity {name}" for name in sorted(set(before) - set(after))]
    for name in sorted(set(before) & set(after)):
        if before[name] != after[name]:
            dropped = {
                field: (before[name].get(field), after[name].get(field))
                for field in set(before[name]) | set(after[name])
                if before[name].get(field) != after[name].get(field)
            }
            changes["changed"].append(f"entity {name}: {dropped}")

    for section in ("buttons", "event_types", "flows", "storage", "diagnostics_keys", "scenarios"):
        if old.get(section) != new.get(section):
            changes["changed"].append(f"{section} changed")
            if isinstance(old.get(section), dict) and isinstance(new.get(section), dict):
                for key in sorted(set(old[section]) | set(new[section])):
                    if old[section].get(key) != new[section].get(key):
                        changes["changed"].append(f"  {section}.{key}")
    return changes


def has_changes(changes: dict[str, list[str]]) -> bool:
    """Return True when a diff contains anything."""
    return any(changes.values())


def collect_metadata() -> dict[str, Any]:
    """Return implementation details that are useful for the docs."""
    from custom_components.starlink_remote.const import DOMAIN

    module = inspect.getmodule(inspect.currentframe())
    del module
    return {"domain": DOMAIN}

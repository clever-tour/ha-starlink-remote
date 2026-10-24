#!/usr/bin/env python3
"""Write FEATURES.md and the feature snapshot, or check them for drift.

  python scripts/export_features.py --write   # refresh snapshot + FEATURES.md
  python scripts/export_features.py --check   # fail if either is stale
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from devtools.features import collect, diff, has_changes, load_snapshot, write_snapshot  # noqa: E402

FEATURES_MD = ROOT / "FEATURES.md"
STRINGS = ROOT / "custom_components/starlink_remote/strings.json"

COVERAGE = {
    "config_flow": "tests/test_config_flow.py",
    "coordinator": "tests/test_coordinator.py",
    "entities": "tests/test_entities.py",
    "events": "tests/test_event.py",
    "probe/log": "tests/test_flow_log.py",
    "storage": "tests/test_storage.py",
    "diagnostics": "tests/test_entities.py::test_diagnostics_redacts_the_cookie",
    "package": "tests/test_package.py",
    "hygiene": "tests/test_repo_hygiene.py",
    "mock server": "tests/test_mock_server.py",
    "contract": "tests/test_feature_contract.py",
}


def entity_name(strings: dict, platform: str, key: str) -> str:
    """Return the translated name of an entity, falling back to its key."""
    return (
        strings.get("entity", {}).get(platform, {}).get(key, {}).get("name")
        or key.replace("_", " ").title()
    )


def render(inventory: dict, strings: dict) -> str:
    """Render FEATURES.md from the inventory."""
    entities = inventory["entities"]
    flows = inventory["flows"]
    lines: list[str] = []
    add = lines.append

    add("# Features\n")
    add(
        "The complete, testable feature set of the integration. It is generated from\n"
        "the integration's own entity descriptions (`make features`), so it cannot\n"
        "drift from the code: `make features-check` fails when a feature appears,\n"
        "disappears or changes shape without this file and `devtools/features/snapshot.json`\n"
        "being regenerated.\n"
    )
    add(
        f"Counts: **{len(entities)} entities**, "
        f"**{len(inventory['buttons'])} buttons**, "
        f"**{len(inventory['event_types'])} event types**, "
        f"**{sum(len(steps) for steps in flows.values())} flow steps**, "
        f"**{len(inventory['scenarios'])} mock scenarios**.\n"
    )

    for platform, title in (
        ("sensor", "Sensors"),
        ("binary_sensor", "Binary sensors"),
        ("button", "Buttons"),
        ("event", "Event entities"),
    ):
        rows = [item for item in entities if item["platform"] == platform]
        if not rows:
            continue
        add(f"## {title}\n")
        add("| Entity | Devices | Unit | Device class | State class | Category |")
        add("| --- | --- | --- | --- | --- | --- |")
        for item in rows:
            add(
                f"| {entity_name(strings, platform, item['translation_key'])} `{item['key']}` "
                f"| {', '.join(item['dev_types'])} "
                f"| {item['unit'] or '-'} "
                f"| {(item['device_class'] or '-').replace('SensorDeviceClass.', '').replace('BinarySensorDeviceClass.', '')} "
                f"| {(item['state_class'] or '-').replace('SensorStateClass.', '')} "
                f"| {(item['entity_category'] or '-').replace('EntityCategory.', '')} |"
            )
        add("")

    add("## Button commands\n")
    add("| Button | Devices | Request field | Protobuf request |")
    add("| --- | --- | --- | --- |")
    for item in inventory["buttons"]:
        add(
            f"| `{item['key']}` | {', '.join(item['dev_types'])} "
            f"| `{item['request_field']}` | `{item['request_type']}` |"
        )
    add("")

    add("## Event types\n")
    add("| Type | Meaning |")
    add("| --- | --- |")
    for event_type in inventory["event_types"]:
        add(f"| `{event_type}` | {inventory['event_meanings'].get(event_type, '-')} |")
    add("")

    add("## Flows\n")
    for name, steps in flows.items():
        add(f"- **{name}**: " + ", ".join(f"`{step}`" for step in steps))
    add("")

    add("## Account and session features\n")
    add("- Auto-discovery of every dish and router on the account (service-lines API + portal scrape).")
    add("- Several entries per account, each with its own cookie, storage directory and entities.")
    add("- Staged cookie check (`parse`, `portal`, `account`, `lines`, `discover`) rendered as a log in every dialog.")
    add("- Session priming and cookie rotation, persisted with mode 0600.")
    add("- Expiry detection with a 60 s grace window, a fixable repair issue and a persistent notification.")
    add("- Setup, options and re-authentication dialogs; repair fix flow reuses the same check.")
    add("- Migration of v1/v2 config entries and of the flat storage layout.")
    add("- Diagnostics download with the cookie redacted.")
    add("")

    add("## Account data features\n")
    add("- Data usage of the current billing cycle (GB) with cycle window, plan bucket, limit and per-day series.")
    add("- Auto-sensing source: annotated aggregate first, then telemetry byte counters, then the data-block CSV export; the working source is remembered.")
    add("- Zero-total fallback to per-bucket lines, then to the daily series.")
    add("- Router Wi-Fi client counts per band, WAN counters, bypass flag, versions.")
    add("- Dish alerts and outage history; the event platform diffs every poll and carries a readable `summary`.")
    add("- A **Last Event** sensor per device exposes the newest event text plus its raw detail (cause, duration, alert, before/after, timestamp).")
    add("")

    add("## Mock scenarios\n")
    add("| Scenario | Entities | What it exercises |")
    add("| --- | --- | --- |")
    for name, description in inventory["scenarios"].items():
        add(
            f"| `{name}` | {inventory['scenario_expectations'].get(name, '?')} "
            f"| {description} |"
        )
    add("")

    add("## How the features are verified\n")
    add("| Area | Test |")
    add("| --- | --- |")
    for area, path in COVERAGE.items():
        add(f"| {area} | `{path}` |")
    add("")
    add("Every iteration:")
    add("")
    add("```bash")
    add("make test            # features are exercised against the mock cloud")
    add("make features-check  # this file and the snapshot match the code")
    add("make live-features   # optional: compare the test instance against the contract")
    add("```")
    add("")

    add("## Known limitations\n")
    add("- `Searching Events` counts cause `SEARCHING`, which the protobuf enum does not use; the dish reports `NO_SATS`.")
    add("- `GPS Valid` / `SNR Above Noise Floor` stay `unknown` when the firmware omits those fields.")
    add("- Routers expose no client list over gRPC on api_version 129; counts come from account telemetry.")
    add("- Button and event entities have no state until pressed/fired (Home Assistant semantics).")
    add("")
    return "\n".join(lines)


def main() -> int:
    """Run the requested action."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="refresh snapshot and FEATURES.md")
    parser.add_argument("--check", action="store_true", help="fail if either is stale")
    args = parser.parse_args()

    inventory = collect()
    rendered = render(inventory, json.loads(STRINGS.read_text(encoding="utf-8")))

    if args.write:
        path = write_snapshot(inventory)
        FEATURES_MD.write_text(rendered, encoding="utf-8")
        print(f"wrote {path.relative_to(ROOT)} and {FEATURES_MD.relative_to(ROOT)}")
        return 0

    changes = diff(load_snapshot(), inventory)
    stale_md = rendered != FEATURES_MD.read_text(encoding="utf-8") if FEATURES_MD.exists() else True

    if has_changes(changes):
        print("feature snapshot is stale: run `make features`")
        for kind in ("added", "removed", "changed"):
            for entry in changes[kind]:
                print(f"  {kind}: {entry}")
    if stale_md:
        print("FEATURES.md is stale: run `make features`")
    if has_changes(changes) or stale_md:
        return 1
    print("feature inventory matches the snapshot and FEATURES.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

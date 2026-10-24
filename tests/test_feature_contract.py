"""The feature contract.

`devtools/features/snapshot.json` freezes every entity, button, event type,
flow step and storage file. These tests fail when a feature disappears, appears
or changes shape without the snapshot being regenerated (`make features`), and
when the entities Home Assistant actually creates do not match the contract.
"""
from __future__ import annotations

import json
from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.starlink_remote.const import DOMAIN
from devtools.features import collect, diff, has_changes, load_snapshot

from .conftest import setup_entry

SNAPSHOT = load_snapshot()
COMPONENT = __import__("pathlib").Path(__file__).resolve().parents[1] / "custom_components/starlink_remote"


def expected_counts() -> dict[str, int]:
    """Return how many entities each platform.key must produce for one dish+router."""
    counts: dict[str, int] = {}
    for item in SNAPSHOT["entities"]:
        devices = 0
        if "global" in item["dev_types"]:
            devices = 1
        else:
            devices += 1 if "dish" in item["dev_types"] else 0
            devices += 1 if "router" in item["dev_types"] else 0
        counts[f"{item['platform']}.{item['key']}"] = devices
    return counts


def registry_entries(hass: Any) -> list[Any]:
    """Return the entity registry rows of this integration."""
    entry_id = hass.config_entries.async_entries(DOMAIN)[0].entry_id
    return list(er.async_entries_for_config_entry(er.async_get(hass), entry_id))


def key_of(entry: Any) -> str:
    """Return the description key of a registry row.

    Matched on the longest key that fits, because "searching_events" also ends
    with the shorter key "events".
    """
    matches = sorted(
        (
            item
            for item in SNAPSHOT["entities"]
            if item["platform"] == entry.domain
            and entry.unique_id.endswith(f"_{item['key']}")
        ),
        key=lambda item: len(item["key"]),
        reverse=True,
    )
    assert matches, f"no description for {entry.entity_id} ({entry.unique_id})"
    return f"{entry.domain}.{matches[0]['key']}"


def test_inventory_matches_the_snapshot() -> None:
    """A feature change has to be recorded, not discovered later."""
    changes = diff(SNAPSHOT, collect())
    assert not has_changes(changes), changes


def test_every_entity_has_translations() -> None:
    """Names come from the translation files, so every key must be there."""
    strings = json.loads((COMPONENT / "strings.json").read_text())
    english = json.loads((COMPONENT / "translations/en.json").read_text())
    for item in SNAPSHOT["entities"]:
        platform, key = item["platform"], item["translation_key"]
        assert key in strings["entity"][platform], f"strings.json lacks {platform}.{key}"
        assert key in english["entity"][platform], f"en.json lacks {platform}.{key}"
        assert strings["entity"][platform][key].get("name")


async def test_created_entities_match_the_contract(hass: Any, config_entry: Any) -> None:
    """Home Assistant gets exactly the entities the contract lists - no more, no less."""
    counts: dict[str, int] = {}
    for entry in registry_entries(hass):
        key = key_of(entry)
        counts[key] = counts.get(key, 0) + 1

    expected = expected_counts()
    assert counts == expected


async def test_entity_metadata_matches_the_contract(hass: Any, config_entry: Any) -> None:
    """Units, device classes, state classes and categories are part of the contract."""
    for entry in registry_entries(hass):
        state = hass.states.get(entry.entity_id)
        assert state is not None, f"{entry.entity_id} has no state"
        item = max(
            (
                item
                for item in SNAPSHOT["entities"]
                if entry.unique_id.endswith(f"_{item['key']}")
                and item["platform"] == entry.domain
            ),
            key=lambda item: len(item["key"]),
        )
        assert state.attributes.get("unit_of_measurement") == item["unit"], entry.entity_id
        assert str(state.attributes.get("device_class")) == str(item["device_class"]), entry.entity_id
        assert str(state.attributes.get("state_class")) == str(item["state_class"]), entry.entity_id
        assert str(entry.entity_category) == str(item["entity_category"]), entry.entity_id


async def test_buttons_are_present_and_wired(hass: Any, config_entry: Any, cloud: Any) -> None:
    """Every button exists per device type and sends its own protobuf request."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    sent: list[tuple[str, str, str]] = []

    async def fake_send(target_id: str, field: str, data: Any) -> bool:
        sent.append((target_id, field, type(data).__name__))
        return True

    coordinator.async_send_command = fake_send

    for button in SNAPSHOT["buttons"]:
        for dev_type in button["dev_types"]:
            target = cloud.terminal_target if dev_type == "dish" else cloud.router_target
            entry = next(
                item
                for item in registry_entries(hass)
                if item.domain == "button"
                and item.unique_id.endswith(f"_{button['key']}")
                and item.unique_id.startswith(f"{config_entry.entry_id}_{target}_")
            )
            sent.clear()
            await hass.services.async_call(
                "button", "press", {"entity_id": entry.entity_id}, blocking=True
            )
            await hass.async_block_till_done()
            assert sent == [(target, button["request_field"], button["request_type"])], button


async def test_event_types_match_the_contract(hass: Any, config_entry: Any) -> None:
    """The event platform declares every type the contract knows."""
    states = [
        state
        for state in hass.states.async_all("event")
        if "starlink" in state.entity_id
    ]
    assert states
    for state in states:
        assert sorted(state.attributes["event_types"]) == SNAPSHOT["event_types"]


async def test_flow_steps_have_translations() -> None:
    """Every implemented step is described by strings.json."""
    strings = json.loads((COMPONENT / "strings.json").read_text())
    sections = {
        "config": strings["config"]["step"],
        "options": strings["options"]["step"],
        "repair": strings["issues"]["session_expired"]["fix_flow"]["step"],
    }
    for name, steps in SNAPSHOT["flows"].items():
        described = set(sections[name])
        implemented = set(steps)
        assert described <= implemented, f"{name}: described but not implemented {described - implemented}"
        # Progress-only steps are described under "progress", not "step".
        progress = set(strings[name].get("progress", {})) if name in strings else set()
        # Steps that only delegate or report have no translation of their own.
        delegating = {"connect", "failed", "reauth", "reauth_done"}
        missing = implemented - described - progress - delegating
        assert not missing, f"{name}: implemented but not translated {missing}"


async def test_diagnostics_shape(hass: Any, config_entry: Any) -> None:
    """The diagnostics download keeps the documented top-level shape."""
    from custom_components.starlink_remote.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert sorted(diagnostics) == sorted(SNAPSHOT["diagnostics_keys"])
    assert sorted(diagnostics["entry"]) >= ["cookie", "data_keys", "options", "state", "title"]
    assert sorted(diagnostics["coordinator"]) >= [
        "auth_failure_active",
        "discovered_ids",
        "last_update_success",
        "service_lines_available",
        "update_interval",
    ]


def test_storage_layout_is_part_of_the_contract() -> None:
    """The on-disk layout is documented and frozen."""
    from custom_components.starlink_remote import storage

    assert storage.HISTORY_FILE in SNAPSHOT["storage"]["files"]
    assert SNAPSHOT["storage"]["dir"] == "starlink-remote-cookie-storage"


@pytest.mark.parametrize("scenario", sorted(SNAPSHOT["scenarios"]))
async def test_scenarios_keep_every_feature(hass: Any, starlink: Any, scenario: str) -> None:
    """A data-bearing scenario exposes the whole feature set, never a subset.

    A scenario without a usable session is the other half of the contract: setup
    still succeeds (or retries cleanly) and no half-populated entity set is left
    behind.
    """
    starlink.apply_scenario(scenario)
    await setup_entry(hass, entry_id=scenario)

    counts: dict[str, int] = {}
    for entry in registry_entries(hass):
        key = key_of(entry)
        counts[key] = counts.get(key, 0) + 1

    expectation = SNAPSHOT["scenario_expectations"][scenario]
    if expectation == "full":
        assert counts == expected_counts()
    else:
        assert counts == {}, f"{scenario} left entities behind: {counts}"


async def test_no_unknown_or_unavailable_sensor_states(
    hass: Any, config_entry: Any
) -> None:
    """Every sensor and binary sensor has a real value with a complete poll.

    Buttons and event entities are excluded on purpose: Home Assistant gives them
    no state until they are pressed or fired.
    """
    broken = [
        (state.entity_id, state.state)
        for state in hass.states.async_all()
        if state.entity_id.split(".")[0] in ("sensor", "binary_sensor")
        and "starlink" in state.entity_id
        and state.state in ("unknown", "unavailable")
    ]
    assert broken == []

"""Entity values, attributes, controls and the event entity."""
from __future__ import annotations

import json
from typing import Any

import pytest

from custom_components.starlink_remote.const import CONF_COOKIE
from devtools.starlink_mock import Cloud

from .conftest import find_entity


@pytest.mark.parametrize(
    ("suffix", "contains", "expected"),
    [
        ("_data_usage_total", None, "12.34"),
        ("_state", "dish", "CONNECTED"),
        ("_uptime", "dish", "24.0"),
        ("_downlink_throughput", None, "184.0"),
        ("_uplink_throughput", None, "21.5"),
        ("_ping_latency", None, "31.2"),
        ("_obstruction_fraction", None, "0.42"),
        ("_boresight_azimuth", None, "187.5"),
        ("_tilt_angle", None, "12.4"),
        ("_boot_count", None, "7"),
        ("_searching_events", None, "0"),
        ("_total_outages", None, "0"),
        ("_wifi_clients", None, "4"),
    ],
)
async def test_sensor_values(
    hass: Any, config_entry: Any, suffix: str, contains: str | None, expected: str
) -> None:
    """Each sensor reads its value out of the polled payload."""
    entity_id = find_entity(hass, suffix, contains=contains)
    assert hass.states.get(entity_id).state == expected


async def test_uptime_keeps_seconds_as_attribute(hass: Any, config_entry: Any) -> None:
    """The display unit is hours, the raw API value stays available."""
    state = hass.states.get(find_entity(hass, "_uptime", contains="dish"))
    # protobuf JSON keeps 64-bit counters as strings; the raw value is kept
    assert int(state.attributes["uptime_seconds"]) == 86400


async def test_data_usage_attributes(hass: Any, config_entry: Any) -> None:
    """The cycle window, the bucket and the daily series are attributes."""
    state = hass.states.get(find_entity(hass, "_data_usage_total"))
    assert state.attributes["plan_bucket"] == "Priority"
    assert state.attributes["usage_limit_gb"] == 50
    assert state.attributes["daily_usage_gb"] == [1.2, 0.8, 2.4, 0.4, 3.1]
    assert state.attributes["usage_source"] == "annotated"
    assert state.attributes["usage_field"] == "totalAmountGB"


async def test_wifi_client_attributes(hass: Any, config_entry: Any) -> None:
    """Per-band counts and WAN counters sit next to the client count."""
    state = hass.states.get(find_entity(hass, "_wifi_clients"))
    assert state.attributes["clients_2ghz"] == 2
    assert state.attributes["clients_5ghz"] == 2
    assert state.attributes["wifi_bypassed"] is False


async def test_binary_sensors(hass: Any, config_entry: Any) -> None:
    """Connectivity is on for both devices while the dish is not stowed."""
    dish = hass.states.get(find_entity(hass, "_connected", domain="binary_sensor", contains="dish"))
    router = hass.states.get(
        find_entity(hass, "_connected", domain="binary_sensor", contains="router")
    )
    assert dish.state == "on"
    assert router.state == "on"


async def test_event_entity_exposes_all_event_types(hass: Any, config_entry: Any) -> None:
    """The event platform declares every type it can report."""
    state = hass.states.get(find_entity(hass, "_events", domain="event", contains="dish"))
    assert set(state.attributes["event_types"]) == {
        "rebooted",
        "state_changed",
        "searching",
        "obstructed",
        "outage",
        "alert",
        "update_state_changed",
        "clients_changed",
    }


async def test_reboot_and_stow_buttons_send_commands(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """Pressing a button hands the right protobuf request to the coordinator."""
    coordinator = hass.data["starlink_remote"][config_entry.entry_id]
    sent: list[tuple[str, str, str]] = []

    async def fake_send(target_id: str, field: str, data: Any) -> bool:
        sent.append((target_id, field, type(data).__name__))
        return True

    coordinator.async_send_command = fake_send

    reboot_button = find_entity(hass, "_reboot", domain="button", contains="dish")
    stow = next(
        state.entity_id
        for state in hass.states.async_all("button")
        if state.entity_id.endswith("_stow") and "unstow" not in state.entity_id
    )
    await hass.services.async_call("button", "press", {"entity_id": reboot_button}, blocking=True)
    await hass.services.async_call("button", "press", {"entity_id": stow}, blocking=True)
    await hass.async_block_till_done()

    assert sent == [
        (cloud.terminal_target, "reboot", "RebootRequest"),
        (cloud.terminal_target, "dish_stow", "DishStowRequest"),
    ]


async def test_diagnostics_redacts_the_cookie(hass: Any, config_entry: Any) -> None:
    """Diagnostics are pasted into public issues, so they carry no credential."""
    from custom_components.starlink_remote.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    dumped = json.dumps(diagnostics)

    assert config_entry.data[CONF_COOKIE] not in dumped
    assert "sso_token_mock" not in dumped
    assert "access_token_mock" not in dumped
    assert diagnostics["data_usage"]["total_gb"] == 12.34
    assert diagnostics["coordinator"]["service_lines_available"] is True

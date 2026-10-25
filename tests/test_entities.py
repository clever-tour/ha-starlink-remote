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
        ("_data_usage_total", None, "12"),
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
    assert state.attributes["total_gb_exact"] == 12.34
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

    # The reviewer's points: the title carries the account tail, and hardware
    # ids are personal data - none of it may reach a public issue.
    assert diagnostics["entry"]["title"] == "**REDACTED**"
    assert diagnostics["coordinator"]["discovered_ids"] == "**REDACTED**"
    assert sorted(diagnostics["devices"]) == ["device_1", "device_2"]
    for device in diagnostics["devices"].values():
        assert device["device_info"].get("id") == "**REDACTED**"
    assert "01020304" not in json.dumps(diagnostics)


async def test_router_power_sensor_only_exists_when_reported(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A bypassed router reports no PoE power, so it gets no power entity."""
    router_power = [
        state
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith("_power") and "router" in state.entity_id
    ]
    assert router_power == [], "router power entity created without PoE stats"


async def test_power_sensor_reads_poe_watts(hass: Any, starlink: Cloud) -> None:
    """A router that powers the dish reports its draw in watts."""
    from .conftest import setup_entry

    starlink.apply_scenario("router_power")
    await setup_entry(hass, entry_id="power")

    power = [
        state
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith("_power") and "router" in state.entity_id
    ]
    assert len(power) == 1
    assert power[0].state == "48.5"
    assert power[0].attributes["unit_of_measurement"] == "W"
    assert power[0].attributes["device_class"] == "power"


async def test_dish_power_from_the_history_series(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """The dish's power series is averaged exactly like the app's 15-minute tile."""
    power = [
        state
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith("_power") and "dish" in state.entity_id
    ]
    assert len(power) == 1
    assert power[0].state == "18.0"
    assert power[0].attributes["unit_of_measurement"] == "W"
    assert power[0].attributes["samples"] == 900
    assert power[0].attributes["window_minutes"] == 15.0


def test_global_host_is_stable_across_discovery_order() -> None:
    """The account-wide sensors keep one unique id when discovery order changes."""
    from custom_components.starlink_remote.sensor import global_host_id

    devices = {
        "ut_b": {"type": "dish"},
        "Router-2": {"type": "router"},
        "ut_a": {"type": "dish"},
        "Router-1": {"type": "router"},
    }
    expected = global_host_id(devices)
    assert expected == "ut_a"
    reversed_devices = dict(reversed(list(devices.items())))
    assert global_host_id(reversed_devices) == expected
    assert global_host_id({"Router-2": {"type": "router"}, "Router-1": {"type": "router"}}) == "Router-1"
    assert global_host_id({}) is None

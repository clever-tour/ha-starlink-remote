"""Event detection: the differences between two polls of one device."""
from __future__ import annotations

from typing import Any

from custom_components.starlink_remote.const import DOMAIN
from custom_components.starlink_remote.event import detect_events

from .conftest import find_entity


def device(
    *,
    bootcount: int = 7,
    uptime: int = 1000,
    state: str = "CONNECTED",
    outages: list[dict[str, Any]] | None = None,
    alerts: dict[str, bool] | None = None,
    update: str | None = None,
    clients: int | None = None,
    router_alerts: list[str] | None = None,
) -> dict[str, Any]:
    """Return a per-device payload shaped like the coordinator publishes them."""
    status: dict[str, Any] = {
        "device_info": {"bootcount": bootcount},
        "device_state": {"uptime_s": uptime},
        "state": state,
    }
    if alerts is not None:
        status["alerts"] = alerts
    if update is not None:
        status["software_update_stats"] = {"state": update}
    payload: dict[str, Any] = {"status": status, "history": {"outages": outages or []}}
    if clients is not None:
        payload["wifi_clients"] = {"count": clients}
    if router_alerts is not None:
        payload["alerts"] = router_alerts
    return payload


def test_first_poll_is_only_a_baseline() -> None:
    """The world existing is not an event."""
    assert detect_events({}, device()) == []


def test_bootcount_increase_is_a_reboot() -> None:
    """A dish that counted one more boot has restarted."""
    events = detect_events(device(bootcount=7), device(bootcount=8))
    assert [event["event_type"] for event in events] == ["rebooted"]
    assert events[0]["attributes"]["bootcount"] == 8


def test_uptime_drop_is_a_reboot() -> None:
    """A router reports no boot counter, so a lower uptime is the signal."""
    events = detect_events(device(uptime=5000), device(uptime=12))
    assert [event["event_type"] for event in events] == ["rebooted"]


def test_state_change_carries_both_sides() -> None:
    """A transition reports where it came from and where it went."""
    events = detect_events(device(state="CONNECTED"), device(state="STOWED"))
    assert events[0] == {"event_type": "state_changed", "attributes": {"from": "CONNECTED", "to": "STOWED"}}


def test_known_outage_is_reported_once() -> None:
    """Outages are keyed by cause and start, so a poll does not repeat them."""
    outage = {"cause": "OBSTRUCTED", "start": "2026-10-20T10:00:00Z", "duration_s": 30}
    first = detect_events(device(), device(outages=[outage]))
    second = detect_events(device(outages=[outage]), device(outages=[outage]))

    assert [event["event_type"] for event in first] == ["obstructed"]
    assert second == []


def test_unknown_outage_cause_falls_back_to_outage() -> None:
    """A cause the platform does not model still reaches the logbook."""
    outage = {"cause": "NO_SATS", "start": "2026-10-20T11:00:00Z", "duration_s": 5}
    events = detect_events(device(), device(outages=[outage]))
    assert events[0]["event_type"] == "outage"
    assert events[0]["attributes"]["cause"] == "NO_SATS"


def test_new_alert_from_dish_and_router() -> None:
    """Alerts are only reported when they turn on."""
    dish_events = detect_events(device(alerts={}), device(alerts={"thermal_throttle": True}))
    router_events = detect_events(device(router_alerts=[]), device(router_alerts=["wan_down"]))

    assert dish_events[0]["event_type"] == "alert"
    assert dish_events[0]["attributes"] == {"alert": "thermal_throttle", "source": "dish"}
    assert router_events[0]["attributes"] == {"alert": "wan_down", "source": "router"}
    assert detect_events(device(alerts={"thermal_throttle": True}), device(alerts={"thermal_throttle": True})) == []


def test_software_update_transition() -> None:
    """The router reports a failed update as a state transition."""
    events = detect_events(device(update="FETCHING"), device(update="FAULTED"))
    assert events[0]["event_type"] == "update_state_changed"
    assert events[0]["attributes"] == {"from": "FETCHING", "to": "FAULTED"}


def test_clients_changed_reports_the_delta() -> None:
    """A Wi-Fi client joining or leaving is the only client signal the API gives."""
    events = detect_events(device(clients=4), device(clients=5))
    assert events[0] == {"event_type": "clients_changed", "attributes": {"from": 4, "to": 5}}


async def test_event_entity_fires_on_a_reboot(hass: Any, config_entry: Any, cloud: Any) -> None:
    """The event entity publishes what the detector found on a coordinator update."""
    entity_id = find_entity(hass, "_events", domain="event", contains="dish")
    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    # The first coordinator update after the entity exists is the baseline.
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    before = hass.states.get(entity_id)

    cloud.dish.bootcount += 1
    cloud.dish.uptime_s = 30
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    after = hass.states.get(entity_id)
    assert after.state != before.state or after.attributes.get("event_type")
    assert after.attributes.get("event_type") == "rebooted"


async def test_event_attributes_carry_a_summary(hass: Any, config_entry: Any, cloud: Any) -> None:
    """A fired event carries human-readable text next to the raw detail."""
    entity_id = find_entity(hass, "_events", domain="event", contains="dish")
    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    cloud.dish.bootcount += 1
    cloud.dish.uptime_s = 45
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    attributes = hass.states.get(entity_id).attributes
    assert attributes["event_type"] == "rebooted"
    assert attributes["summary"].startswith("restarted")


async def test_last_event_sensor_shows_the_content(hass: Any, config_entry: Any, cloud: Any) -> None:
    """The Last Event sensor keeps the event text and its detail as attributes."""
    entity_id = find_entity(hass, "_last_event", contains="dish")
    assert hass.states.get(entity_id).state == "no event yet"

    coordinator = hass.data[DOMAIN][config_entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    cloud.dish.bootcount += 1
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state.state.startswith("restarted")
    assert state.attributes["event_type"] == "rebooted"
    assert "when" in state.attributes

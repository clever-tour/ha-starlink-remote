"""The poll: device discovery, account values and the session-expiry alert."""
from __future__ import annotations

import time
from typing import Any

from homeassistant.helpers import issue_registry as ir

from custom_components.starlink_remote.const import (
    DATA_DEVICES,
    DATA_USAGE,
    DATA_WIFI_CLIENTS,
    DOMAIN,
    ISSUE_SESSION_EXPIRED,
    USAGE_SOURCE_ANNOTATED,
    USAGE_SOURCE_EXPORT,
    USAGE_SOURCE_TELEMETRY,
)
from devtools.starlink_mock import Cloud


def _coordinator(hass: Any, entry: Any) -> Any:
    return hass.data[DOMAIN][entry.entry_id]


async def _refresh(hass: Any, coordinator: Any) -> None:
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_poll_publishes_both_devices(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """Discovery finds the dish and the router, and both are polled."""
    coordinator = _coordinator(hass, config_entry)
    devices = coordinator.data[DATA_DEVICES]

    assert set(devices) == {cloud.terminal_target, cloud.router_target}
    assert devices[cloud.terminal_target]["type"] == "dish"
    assert devices[cloud.router_target]["type"] == "router"


async def test_dish_telemetry_is_parsed(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """Status and history from the gRPC-Web frames land in the device payload."""
    coordinator = _coordinator(hass, config_entry)
    dish = coordinator.data[DATA_DEVICES][cloud.terminal_target]

    assert dish["status"]["downlink_throughput_bps"] == 184_000_000
    assert dish["status"]["pop_ping_latency_ms"] == 31.2
    assert dish["status"]["state"] == "CONNECTED"
    assert dish["status"]["device_info"]["bootcount"] == 7
    assert dish["history"].get("outages", []) == []


async def test_router_clients_come_from_account_telemetry(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """The router's client counts are read from the telemetry snapshot."""
    coordinator = _coordinator(hass, config_entry)
    router = coordinator.data[DATA_DEVICES][cloud.router_target]

    clients = router[DATA_WIFI_CLIENTS]
    assert clients["count"] == 4
    assert clients["count_2ghz"] == 2
    assert clients["count_5ghz"] == 2
    assert clients["bypassed"] is False
    assert clients["wan_rx_bytes"] == 8_589_934_592


async def test_account_data_usage(hass: Any, config_entry: Any) -> None:
    """The billing-cycle total is the account figure, not a dish counter."""
    coordinator = _coordinator(hass, config_entry)
    usage = coordinator.data[DATA_USAGE]

    assert usage["total_gb"] == 12.34
    assert usage["bucket"] == "Priority"
    assert usage["limit_gb"] == 50
    assert usage["source"] == USAGE_SOURCE_ANNOTATED
    assert usage["field"] == "totalAmountGB"
    assert usage["daily_gb"] == [1.2, 0.8, 2.4, 0.4, 3.1]
    assert usage["lines"] == 1


async def test_expired_access_cookie_is_retried_with_a_bearer_token(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A live SSO cookie with an expired access token still polls."""
    cloud.apply_scenario("expired_access_cookie")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    assert coordinator._bearer_token
    assert coordinator.data[DATA_USAGE]["total_gb"] == 12.34
    devices = coordinator.data[DATA_DEVICES]
    assert devices[cloud.terminal_target]["status"]["state"] == "CONNECTED"


async def test_usage_sums_every_service_line(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """An account with two service lines gets the total of both, not of the first."""
    cloud.apply_scenario("multi_service_line")
    coordinator = _coordinator(hass, config_entry)
    # Drop the cached inventory so the second line is discovered now (the
    # service-lines payload is cached for an hour in production).
    coordinator._service_lines = None
    coordinator._service_lines_read_at = 0.0
    await _refresh(hass, coordinator)

    usage = coordinator.data[DATA_USAGE]
    assert usage["total_gb"] == 13.84
    assert usage["lines"] == 2


async def test_zero_cycle_total_falls_back_to_the_bucket_lines(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A cycle whose total is 0 but whose buckets carry usage is not flat 0."""
    cloud.apply_scenario("zero_usage_total")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    usage = coordinator.data[DATA_USAGE]
    assert usage["total_gb"] == 7.9
    assert usage["source"] == USAGE_SOURCE_ANNOTATED
    assert usage["field"] == "dailyData"


async def test_bypassed_router_reports_zero_clients(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """Bypass mode is a real reading: 0 clients and the flag set."""
    cloud.apply_scenario("bypassed_router")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    clients = coordinator.data[DATA_DEVICES][cloud.router_target][DATA_WIFI_CLIENTS]
    assert clients["count"] == 0
    assert clients["bypassed"] is True


async def test_disabled_dish_reports_the_disablement_code(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A non-OKAY disablement code is surfaced verbatim, not hidden."""
    cloud.apply_scenario("disabled")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    dish = coordinator.data[DATA_DEVICES][cloud.terminal_target]
    assert dish["status"]["state"] == "NO_ACTIVE_ACCOUNT"


async def test_outages_are_counted(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """Outage history is preserved for the event platform and the sensors."""
    cloud.apply_scenario("degraded")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    history = coordinator.data[DATA_DEVICES][cloud.terminal_target]["history"]
    assert [row["cause"] for row in history["outages"]] == ["OBSTRUCTED", "NO_SATS"]


async def test_usage_falls_back_to_telemetry_counters(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """When the aggregate refuses, the account byte counters carry the figure."""
    cloud.apply_scenario("usage_fallback_telemetry")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    usage = coordinator.data[DATA_USAGE]
    assert usage["total_gb"] == 9.0
    assert usage["source"] == USAGE_SOURCE_TELEMETRY
    assert coordinator._usage_source == USAGE_SOURCE_TELEMETRY


async def test_usage_falls_back_to_the_data_block_export(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """The CSV export is the last resort when it carries a consumed column."""
    cloud.apply_scenario("usage_fallback_export")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)

    usage = coordinator.data[DATA_USAGE]
    assert usage["total_gb"] == 4.75
    assert usage["source"] == USAGE_SOURCE_EXPORT


async def test_usage_keeps_the_working_source(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """Once a source answered, it is asked first on the following polls."""
    cloud.apply_scenario("usage_fallback_telemetry")
    coordinator = _coordinator(hass, config_entry)
    await _refresh(hass, coordinator)
    await _refresh(hass, coordinator)
    assert coordinator.data[DATA_USAGE]["total_gb"] == 9.0
    assert coordinator.data[DATA_USAGE]["source"] == USAGE_SOURCE_TELEMETRY


async def test_expired_session_raises_a_repair_and_clears_it_again(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A session rejected past the grace period becomes a fixable issue."""
    coordinator = _coordinator(hass, config_entry)
    cloud.apply_scenario("expired")
    # Pretend the session has been failing for longer than the grace period.
    coordinator._auth_failure_start = time.time() - 120
    await _refresh(hass, coordinator)

    issues = ir.async_get(hass).issues
    assert any(issue.translation_key == ISSUE_SESSION_EXPIRED for issue in issues.values())

    # A working session again clears the issue without user interaction.
    cloud.apply_scenario("healthy")
    coordinator._notification_sent = True
    await _refresh(hass, coordinator)
    await hass.async_block_till_done()

    issues = ir.async_get(hass).issues
    assert not any(
        issue.translation_key == ISSUE_SESSION_EXPIRED for issue in issues.values()
    )


async def test_rotated_cookie_is_persisted(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """The portal rotates the session; the rotated jar is written back to disk."""
    from custom_components.starlink_remote import storage

    path = storage.cookie_path(hass, config_entry.entry_id)
    with open(path, encoding="utf-8") as handle:
        stored = handle.read()
    assert "Starlink.Com.Access" in stored
    assert "rotated_access" in stored


def test_energy_delta_never_counts_the_same_time_twice() -> None:
    """Only the elapsed part of the window is integrated."""
    from custom_components.starlink_remote.coordinator import StarlinkCoordinator

    # 18 W for 60 s = 0.3 Wh, even though the series covers 900 s.
    assert round(StarlinkCoordinator.energy_delta_wh(18.0, 60, 900), 4) == 0.3
    # A gap longer than the series cannot be integrated past the window.
    assert round(StarlinkCoordinator.energy_delta_wh(18.0, 3600, 900), 4) == 4.5
    assert StarlinkCoordinator.energy_delta_wh(0.0, 60, 900) == 0.0
    assert StarlinkCoordinator.energy_delta_wh(18.0, 0, 900) == 0.0


async def test_energy_total_accumulates(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """The Energy sensor integrates the dish power series over elapsed time."""
    coordinator = _coordinator(hass, config_entry)
    assert coordinator.data[DATA_USAGE] is not None
    assert coordinator._energy_wh == 0.0

    # Pretend a minute passed since the first poll.
    coordinator._energy_last_ts -= 60
    await _refresh(hass, coordinator)

    energy = [
        state
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith("_energy") and "dish" in state.entity_id
    ]
    assert len(energy) == 1
    assert float(energy[0].state) > 0
    assert energy[0].attributes["unit_of_measurement"] == "kWh"
    assert coordinator._energy_wh >= 0.25  # ~18 W for 60 s = 0.3 Wh


async def test_expired_cookie_at_startup_raises_the_repair(
    hass: Any, config_entry: Any, cloud: Cloud
) -> None:
    """A cookie that is already dead on startup must still raise the repair.

    The portal answers 200 with a sign-in shell for a dead cookie, so the portal
    probe cannot clear the failure window - only an authenticated API answer can.
    """
    from homeassistant.helpers import issue_registry as ir

    coordinator = _coordinator(hass, config_entry)
    cloud.apply_scenario("expired")
    coordinator._auth_failure_start = time.time() - 120
    coordinator._service_lines = None
    coordinator._service_lines_read_at = 0.0
    await _refresh(hass, coordinator)

    issues = ir.async_get(hass).issues
    assert any(issue.translation_key == ISSUE_SESSION_EXPIRED for issue in issues.values())

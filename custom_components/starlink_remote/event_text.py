"""Readable wording for the event codes Starlink itself reports.

The cloud API returns identifiers - ``DishOutage.Cause`` enum values, the
boolean flags of ``DishAlerts`` and ``WifiAlerts``, and software-update states -
rather than sentences. The Starlink app turns those codes into text client-side;
this module does the same for Home Assistant, using Starlink's own terminology.

Every lookup falls back to the raw code, so a value a future firmware adds is
shown verbatim instead of disappearing or being invented.
"""
from __future__ import annotations

from typing import Any

#: ``SpaceX.API.Device.DishOutage.Cause`` labels.
OUTAGE_CAUSES: dict[str, str] = {
    "UNKNOWN": "Outage of unknown cause",
    "BOOTING": "Dish is booting",
    "STOWED": "Dish is stowed",
    "THERMAL_SHUTDOWN": "Dish shut down because of excessive temperature",
    "NO_SCHEDULE": "No satellite schedule for this location",
    "NO_SATS": "No satellites in view",
    "OBSTRUCTED": "Sky view obstructed",
    "NO_DOWNLINK": "No downlink signal from the satellite",
    "NO_PINGS": "No pings received from the Starlink network",
    "ACTUATOR_ACTIVITY": "Dish motors were moving",
    "CABLE_TEST": "Cable test in progress",
    "SLEEPING": "Dish is in its sleep schedule",
    "MOVING_WHILE_NOT_ALLOWED": "Dish moved while its service does not allow it",
}

#: Dish alert flags (``SpaceX.API.Device.DishAlerts``).
DISH_ALERTS: dict[str, str] = {
    "motors_stuck": "Dish motors are stuck",
    "thermal_throttle": "Dish is thermally throttled",
    "thermal_shutdown": "Dish shut down for thermal protection",
    "mast_not_near_vertical": "Mast is not near vertical",
    "unexpected_location": "Dish is outside its service address",
    "slow_ethernet_speeds": "Ethernet link is slower than expected",
    "slow_ethernet_speeds_100": "Ethernet link negotiated at 100 Mbps",
    "roaming": "Roaming service is active",
    "install_pending": "Installation has not been completed",
    "is_heating": "Snow melt heating is active",
    "power_supply_thermal_throttle": "Power supply is thermally throttled",
    "is_power_save_idle": "Dish is idle in power save",
    "moving_while_not_mobile": "Dish is moving on a stationary service plan",
    "moving_too_fast_for_policy": "Dish is moving faster than its plan allows",
    "dbf_telem_stale": "Dish telemetry is stale",
    "low_motor_current": "Dish motor current is low",
    "lower_signal_than_predicted": "Signal is lower than predicted",
}

#: Router alert flags (``SpaceX.API.Device.WifiAlerts``).
WIFI_ALERTS: dict[str, str] = {
    "thermal_throttle": "Router is thermally throttled",
    "install_pending": "Router installation has not been completed",
    "freshly_fused": "Router fuse was recently replaced",
    "lan_eth_slow_link_10": "LAN Ethernet link negotiated at 10 Mbps",
    "lan_eth_slow_link_100": "LAN Ethernet link negotiated at 100 Mbps",
    "wan_eth_poor_connection": "WAN Ethernet connection is poor",
    "mesh_topology_changing_often": "Mesh topology keeps changing",
    "mesh_unreliable_backhaul": "Mesh backhaul is unreliable",
    "radius_missing_process": "Router authentication process is missing",
    "eth_switch_error": "Router Ethernet switch reported an error",
    "poe_on_dish_unreachable": "Router cannot reach the dish over Power-over-Ethernet",
    "poe_fuse_blown": "Router Power-over-Ethernet fuse is blown",
    "poe_router_overcurrent": "Router Power-over-Ethernet overcurrent",
    "poe_off_current_nominal": "Router Power-over-Ethernet is off",
    "poe_vin_overvoltage": "Router input voltage is too high",
    "poe_vin_undervoltage": "Router input voltage is too low",
}

#: ``SoftwareUpdateState`` labels, plus the states routers have been seen to
#: report in the account telemetry.
UPDATE_STATES: dict[str, str] = {
    "SOFTWARE_UPDATE_STATE_UNKNOWN": "Unknown update state",
    "UNKNOWN": "Unknown update state",
    "IDLE": "Idle",
    "FETCHING": "Downloading the update",
    "DOWNLOADING": "Downloading the update",
    "DOWNLOADING_UPDATE_IMAGE": "Downloading the update image",
    "DOWNLOADING_UPDATE_IMAGE_FAILED": "Downloading the update image failed",
    "PRE_CHECK": "Running pre-install checks",
    "WRITING": "Writing the update",
    "POST_CHECK": "Running post-install checks",
    "REBOOT_REQUIRED": "Restart required to finish the update",
    "DISABLED": "Updates are disabled",
    "FAULTED": "Update failed",
    "INSTALLING": "Installing the update",
    "INSTALL_FAILED": "Installing the update failed",
}

#: ``DishState`` labels.
DEVICE_STATES: dict[str, str] = {
    "CONNECTED": "Connected",
    "SEARCHING": "Searching for satellites",
    "BOOTING": "Booting",
    "UNKNOWN": "Unknown",
    "STOWED": "Stowed",
}


def outage_text(code: str | None) -> str:
    """Return readable text for an outage cause."""
    key = str(code or "").upper()
    return OUTAGE_CAUSES.get(key, code or "Outage")


def alert_text(name: str | None, source: str = "dish") -> str:
    """Return readable text for an alert flag, using the right flag set."""
    key = str(name or "")
    table = WIFI_ALERTS if source == "router" else DISH_ALERTS
    return table.get(key, key.replace("_", " ") or "Alert")


def update_text(state: str | None) -> str:
    """Return readable text for a software-update state."""
    key = str(state or "")
    return UPDATE_STATES.get(key, key.replace("_", " ").capitalize() or "Unknown")


def state_text(state: str | None) -> str:
    """Return readable text for a device state."""
    key = str(state or "")
    return DEVICE_STATES.get(key.upper(), key or "Unknown")


def event_text(event: dict[str, Any]) -> str | None:
    """Return Starlink's wording for an event, or None when it has none.

    Only the differences the API describes by code get a sentence; a restart or
    a client-count change is not named by Starlink and keeps the integration's
    own summary.
    """
    kind = str(event.get("event_type") or "")
    attributes = event.get("attributes") or {}
    if kind in ("searching", "obstructed", "outage"):
        return outage_text(attributes.get("cause") or attributes.get("starlink_code"))
    if kind == "alert":
        return alert_text(attributes.get("alert"), str(attributes.get("source") or "dish"))
    if kind == "update_state_changed":
        return f"{update_text(attributes.get('from'))} → {update_text(attributes.get('to'))}"
    if kind == "state_changed":
        return state_text(attributes.get("to"))
    return None


def event_code(event: dict[str, Any]) -> str | None:
    """Return the verbatim Starlink code behind an event, when there is one."""
    kind = str(event.get("event_type") or "")
    attributes = event.get("attributes") or {}
    if kind in ("searching", "obstructed", "outage"):
        return str(attributes.get("cause") or "") or None
    if kind == "alert":
        return str(attributes.get("alert") or "") or None
    if kind == "update_state_changed":
        return str(attributes.get("to") or "") or None
    if kind == "state_changed":
        return str(attributes.get("to") or "") or None
    return None

"""Event platform for Starlink Remote.

The API is polled, and what it hands back are counters, codes and samples -
not events. The events a user cares about (the dish rebooted, it lost its sky,
an obstruction outage started, an alert came up, the router gave up on a
software update, a Wi-Fi client left) are therefore the differences *between
two polls*, detected here and published as Home Assistant event entities so
they reach the logbook and automations.

Nothing in here touches the local network: the same account polling as the rest
of the integration feeds these entities.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC
from typing import Any

from homeassistant.components.event import EventEntity, EventEntityDescription
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DATA_DEVICES, DOMAIN
from .entity_base import StarlinkEntity
from .event_text import alert_text, outage_text, state_text, update_text

#: Every event type this platform can report. Home Assistant wants the full set
#: up front, so each cause the API is known to use has a type of its own and
#: anything unrecognised falls back to ``outage``.
EVENT_TYPES = (
    "rebooted",
    "state_changed",
    "searching",
    "obstructed",
    "outage",
    "alert",
    "update_state_changed",
    "clients_changed",
)


def detect_events(
    previous: dict[str, Any], current: dict[str, Any]
) -> list[dict[str, Any]]:
    """Return the events that happened between two polls of one device.

    Pure: both arguments are per-device payloads as the coordinator publishes
    them. An empty ``previous`` yields nothing - the first poll is only a
    baseline, the world existing is not an event.
    """
    if not previous:
        return []

    events: list[dict[str, Any]] = []
    prev_status = previous.get("status") or {}
    cur_status = current.get("status") or {}

    # A reboot. The dish counts its boots in device_info; the router exposes no
    # such counter, so a drop in uptime is the equivalent signal there.
    prev_boot = (prev_status.get("device_info") or {}).get("bootcount")
    cur_boot = (cur_status.get("device_info") or {}).get("bootcount")
    prev_uptime, cur_uptime = _uptime(prev_status), _uptime(cur_status)
    if (
        prev_boot is not None and cur_boot is not None and cur_boot > prev_boot
    ) or (
        prev_uptime is not None
        and cur_uptime is not None
        and cur_uptime < prev_uptime
    ):
        events.append(
            {
                "event_type": "rebooted",
                "attributes": {"bootcount": cur_boot, "uptime_s": cur_uptime},
            }
        )

    # The state the app would show: CONNECTED, or the disablement code.
    if prev_status.get("state") != cur_status.get("state") and cur_status.get("state"):
        events.append(
            {
                "event_type": "state_changed",
                "attributes": {
                    "from": prev_status.get("state"),
                    "to": cur_status.get("state"),
                    "starlink_code": cur_status.get("state"),
                    "starlink_text": state_text(cur_status.get("state")),
                },
            }
        )

    # Outages the dish logged since the last poll, keyed by cause and start so
    # the same outage is reported once.
    seen = _outage_keys(previous)
    for outage in (current.get("history") or {}).get("outages") or []:
        if not isinstance(outage, dict) or _outage_key(outage) in seen:
            continue
        raw_cause = outage.get("cause")
        cause = str(raw_cause or "").upper()
        attributes = {
            "cause": raw_cause,
            "starlink_code": cause or None,
            "starlink_text": outage_text(cause),
            **_outage_times(outage),
        }
        events.append(
            {
                "event_type": cause.lower()
                if cause.lower() in ("searching", "obstructed")
                else "outage",
                "attributes": attributes,
            }
        )

    # Alerts: the dish reports a map of flags, the router's arrive as the
    # account telemetry's ActiveAlerts list.
    for name in _alert_names(cur_status.get("alerts")) - _alert_names(
        prev_status.get("alerts")
    ):
        events.append(
            {
                "event_type": "alert",
                "attributes": {
                    "alert": name,
                    "source": "dish",
                    "starlink_code": name,
                    "starlink_text": alert_text(name, "dish"),
                },
            }
        )
    for name in _alert_names(current.get("alerts")) - _alert_names(previous.get("alerts")):
        events.append(
            {
                "event_type": "alert",
                "attributes": {
                    "alert": name,
                    "source": "router",
                    "starlink_code": name,
                    "starlink_text": alert_text(name, "router"),
                },
            }
        )

    # Software update progress (the router reports its failures here).
    prev_update, cur_update = _update_state(prev_status), _update_state(cur_status)
    if prev_update != cur_update and (prev_update or cur_update):
        events.append(
            {
                "event_type": "update_state_changed",
                "attributes": {
                    "from": prev_update,
                    "to": cur_update,
                    "starlink_code": cur_update,
                    "starlink_text": (
                        f"{update_text(prev_update)} → {update_text(cur_update)}"
                    ),
                },
            }
        )

    # Wi-Fi clients coming and going. Only the count is published by the API, so
    # the event identifies the delta and not the client.
    prev_clients, cur_clients = _client_count(previous), _client_count(current)
    if prev_clients is not None and cur_clients is not None and prev_clients != cur_clients:
        events.append(
            {
                "event_type": "clients_changed",
                "attributes": {"from": prev_clients, "to": cur_clients},
            }
        )

    return events


def _uptime(status: dict[str, Any]) -> float | None:
    """Return a status payload's uptime in seconds."""
    value = (status.get("device_state") or {}).get("uptime_s")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _as_seconds(value: Any, *, nano: bool = False) -> float | None:
    """Return a duration in seconds from an int/str of seconds or nanoseconds."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number / 1e9 if nano else number


def _outage_times(outage: dict[str, Any]) -> dict[str, Any]:
    """Return ``duration_s`` and an ISO ``started`` for one outage entry.

    The cloud API reports ``duration_ns`` and ``start_timestamp_ns`` (64-bit, so
    protobuf JSON may hand them over as strings); older payloads used seconds.
    """
    duration = _as_seconds(outage.get("duration_s") or outage.get("duration"))
    if duration is None:
        duration = _as_seconds(outage.get("duration_ns"), nano=True)
    started = outage.get("start") or outage.get("started")
    if started is None:
        start_ns = _as_seconds(outage.get("start_timestamp_ns"), nano=True)
        if start_ns is not None:
            from datetime import datetime

            started = datetime.fromtimestamp(start_ns, tz=UTC).isoformat()
    return {"duration_s": round(duration, 3) if duration is not None else None, "started": started}


def _outage_key(outage: dict[str, Any]) -> str:
    """Return a stable key for one outage entry."""
    start = outage.get("start") or outage.get("started") or ""
    return f"{start}|{outage.get('cause')}"


def _outage_keys(device: dict[str, Any]) -> set[str]:
    """Return the outage keys already present in a payload."""
    return {
        _outage_key(outage)
        for outage in (device.get("history") or {}).get("outages") or []
        if isinstance(outage, dict)
    }


def _alert_names(alerts: Any) -> set[str]:
    """Flatten whichever shape the API used for alerts into plain names."""
    if isinstance(alerts, dict):
        return {str(name) for name, active in alerts.items() if active}
    if isinstance(alerts, (list, tuple)):
        names: set[str] = set()
        for item in alerts:
            if isinstance(item, str):
                names.add(item)
            elif isinstance(item, dict):
                named = item.get("name") or item.get("alert") or item.get("id")
                names.add(str(named) if named else str(sorted(item)))
        return names
    return set()


def _update_state(status: dict[str, Any]) -> str | None:
    """Return the software update state of a device, router or dish spelling."""
    stats = status.get("software_update_stats") or {}
    value = stats.get("state") or stats.get("software_update_state")
    return str(value) if value else None


def _client_count(device: dict[str, Any]) -> int | None:
    """Return the client count published for a router, list or counts shape."""
    clients = device.get("wifi_clients")
    if isinstance(clients, list):
        return len(clients)
    if isinstance(clients, dict):
        return clients.get("count")
    return None


def summarise(event: dict[str, Any]) -> str:
    """Return a one-line description of an event.

    Where the API names the condition, Starlink's own wording is used (see
    ``event_text``), with the verbatim code kept in brackets; events the API does
    not name (a restart, a client-count change) keep the integration's text.
    """
    kind = str(event.get("event_type") or "event")
    attributes = event.get("attributes") or {}
    code = attributes.get("starlink_code")
    text = attributes.get("starlink_text")

    if kind == "rebooted":
        return (
            f"restarted (boot {attributes.get('bootcount')}, "
            f"uptime {attributes.get('uptime_s')} s)"
        )
    if kind == "state_changed":
        return (
            f"state {state_text(attributes.get('from'))} → "
            f"{state_text(attributes.get('to'))}"
        )
    if kind in ("searching", "obstructed", "outage"):
        base = text or outage_text(code or attributes.get("cause"))
        duration = attributes.get("duration_s")
        suffix = f" for {duration:g} s" if isinstance(duration, (int, float)) else ""
        return f"{base} ({code or attributes.get('cause')}){suffix}"
    if kind == "alert":
        return (
            f"{text or alert_text(attributes.get('alert'), str(attributes.get('source') or 'dish'))}"
            f" ({attributes.get('source')})"
        )
    if kind == "update_state_changed":
        return f"software update: {text or update_text(attributes.get('to'))}"
    if kind == "clients_changed":
        return f"Wi-Fi clients {attributes.get('from')} → {attributes.get('to')}"
    return kind


@dataclass(frozen=True, kw_only=True)
class StarlinkEventEntityDescription(EventEntityDescription):
    """Description of a Starlink event entity."""

    dev_types: tuple[str, ...] = ()


EVENT_DESCRIPTIONS = (
    StarlinkEventEntityDescription(
        key="events",
        translation_key="events",
        icon="mdi:timeline-clock-outline",
        event_types=EVENT_TYPES,
        dev_types=("dish", "router"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: Any, async_add_entities: AddEntitiesCallback
) -> None:
    """Create one event entity per device the coordinator discovered."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    devices: dict[str, dict[str, Any]] = coordinator.data.get(DATA_DEVICES, {})

    entities: list[StarlinkEventEntity] = []
    for target_id, dev_data in devices.items():
        for desc in EVENT_DESCRIPTIONS:
            if dev_data.get("type") in desc.dev_types:
                entities.append(StarlinkEventEntity(coordinator, desc, target_id))

    async_add_entities(entities)


class StarlinkEventEntity(StarlinkEntity, EventEntity):
    """The last event observed on one Starlink device.

    Each coordinator update is compared with the previous payload, and every
    difference becomes an event. The first poll after a start only records the
    baseline.
    """

    entity_description: StarlinkEventEntityDescription

    def __init__(self, coordinator: Any, description: Any, target_id: str) -> None:
        """Initialize the entity with an empty baseline."""
        super().__init__(coordinator, description, target_id)
        self._previous: dict[str, Any] = {}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Publish the differences between this poll and the last one."""
        current = (
            self.coordinator.data.get(DATA_DEVICES, {}).get(self.target_id, {})
        )
        previous, self._previous = self._previous, current
        for event in detect_events(previous, current):
            self._trigger_event(
                event["event_type"],
                {**event["attributes"], "summary": summarise(event)},
            )
        super()._handle_coordinator_update()

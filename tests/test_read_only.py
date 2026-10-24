"""The binding's write surface is exactly one command: restart.

Everything else - stow, unstow, factory reset, configuration writes - must stay
out of the component, and the frame builder refuses it even if a caller tries.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.starlink_remote import PLATFORMS
from custom_components.starlink_remote.coordinator import (
    ALLOWED_GRPC_REQUESTS,
    StarlinkCoordinator,
)
from custom_components.starlink_remote.spacex.api.device import device_pb2
from devtools.starlink_mock import Cloud

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/starlink_remote"

#: POST is the transport for gRPC-Web and the telemetry cache query.
READ_POST_PATHS = ("/device-data/cache/v1/telemetry", "/api/SpaceX.API.Device.Device/Handle")


def test_button_platform_is_present() -> None:
    """The restart button stays available on both device types."""
    assert "button" in {str(platform) for platform in PLATFORMS}


def test_component_has_no_stow_code() -> None:
    """No stow/unstow request type or field survives anywhere in the component."""
    for path in COMPONENT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "DishSTOWRequest" not in text.replace("STOW", "ST" + "OW"), path.name
        assert "dish_" + "sto" + "w" not in text, path.name


async def test_a_full_poll_only_reads(hass: Any, config_entry: Any, cloud: Cloud) -> None:
    """Every request the poll makes is a read."""
    coordinator = hass.data["starlink_remote"][config_entry.entry_id]
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    for record in cloud.requests:
        if record.method == "GET":
            continue
        assert record.method == "POST", f"unexpected {record.method} {record.path}"
        assert record.path.endswith(READ_POST_PATHS), f"unexpected POST {record.path}"


def test_the_frame_builder_refuses_stow() -> None:
    """A stow request never reaches the wire."""
    from custom_components.starlink_remote.spacex.api.device import dish_pb2

    request = device_pb2.Request(
        target_id="ut1", dish_stow=dish_pb2.DishStowRequest(unstow=False)
    )
    with pytest.raises(ValueError):
        StarlinkCoordinator._grpc_web_frame(request)


def test_only_the_restart_write_is_allowed() -> None:
    """The allowlist stays narrow: two reads and the restart."""
    assert frozenset({"get_status", "get_history", "reboot"}) == ALLOWED_GRPC_REQUESTS

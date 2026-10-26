"""The repair flow that asks for a fresh cookie when the session expires."""
from __future__ import annotations

from typing import Any

from homeassistant.data_entry_flow import FlowResultType

from custom_components.starlink_remote.const import CONF_COOKIE
from custom_components.starlink_remote.repairs import async_create_fix_flow


async def test_repair_flow_aborts_when_the_entry_is_gone(hass: Any) -> None:
    """Nothing is left to repair once the config entry disappeared."""
    flow = await async_create_fix_flow(hass, "issue", {"entry_id": "does-not-exist"})
    flow.hass = hass

    result = await flow.async_step_init(None)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_found"


async def test_repair_flow_shows_the_cookie_form(hass: Any, config_entry: Any) -> None:
    """The Fix button opens the same cookie dialog as setup."""
    flow = await async_create_fix_flow(
        hass, "issue", {"entry_id": config_entry.entry_id}
    )
    flow.hass = hass

    result = await flow.async_step_init(None)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"


async def test_repair_flow_refuses_input_that_is_not_a_cookie(
    hass: Any, config_entry: Any
) -> None:
    """Obvious mistakes are rejected before anything leaves the instance."""
    flow = await async_create_fix_flow(
        hass, "issue", {"entry_id": config_entry.entry_id}
    )
    flow.hass = hass

    result = await flow.async_step_init({CONF_COOKIE: "https://www.starlink.com"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_repair_flow_ignores_seeded_issue_data(hass: Any, config_entry: Any) -> None:
    """Home Assistant passes the issue data as the first step's input."""
    flow = await async_create_fix_flow(
        hass, "issue", {"entry_id": config_entry.entry_id}
    )
    flow.hass = hass

    result = await flow.async_step_init({"entry_id": config_entry.entry_id})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

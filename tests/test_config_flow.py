"""The cookie dialogs: setup, duplicate accounts, options and re-authentication."""
from __future__ import annotations

import os
from typing import Any

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.starlink_remote import storage
from custom_components.starlink_remote.const import CONF_COOKIE, DOMAIN
from devtools.starlink_mock import Cloud
from devtools.starlink_mock.cloud import ACCOUNT_NUMBER, VALID_COOKIE

from .conftest import ENTRY_TITLE, advance_flow


async def test_setup_flow_creates_entry(hass: Any, starlink: Cloud) -> None:
    """A live cookie walks through the connection log and creates one entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert "log" in result["description_placeholders"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: VALID_COOKIE}
    )
    result = await advance_flow(hass, result)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    log = result["description_placeholders"]["log"]
    for label in (
        "Cookie parsed",
        "Portal primed",
        "Account API answered",
        "Service lines",
        "Hardware discovery",
    ):
        assert label in log
    assert "session is live" in log
    # The credential itself never reaches the dialog text.
    assert "sso_token_mock" not in log
    assert "access_token_mock" not in log
    assert VALID_COOKIE not in log

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ENTRY_TITLE
    assert result["data"][CONF_COOKIE] == VALID_COOKIE
    assert result["result"].unique_id == ACCOUNT_NUMBER


async def test_setup_flow_rejects_input_that_is_not_a_cookie(
    hass: Any, starlink: Cloud
) -> None:
    """A URL or an empty field is refused before anything is sent."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: "https://www.starlink.com/account/home"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}
    # Nothing may be sent to Starlink for input that cannot be a cookie.
    assert starlink.requests == []


async def test_expired_session_returns_the_cookie_form(hass: Any, starlink: Cloud) -> None:
    """A refused cookie ends on the same form with the failing phase marked."""
    starlink.apply_scenario("expired")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: VALID_COOKIE}
    )
    result = await advance_flow(hass, result)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "invalid_auth"}
    log = result["description_placeholders"]["log"]
    assert "❌" in log
    assert "refused" in log
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_account_without_service_lines_reports_it(hass: Any, starlink: Cloud) -> None:
    """A valid session on an account with nothing to poll gets its own error."""
    starlink.apply_scenario("no_service_lines")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: VALID_COOKIE}
    )
    result = await advance_flow(hass, result)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_service_lines"}
    assert "no Starlink service" in result["description_placeholders"]["log"]


async def test_unreachable_api_reports_cannot_connect(hass: Any, starlink: Cloud) -> None:
    """A 5xx from the account API is reported as a connection problem."""
    starlink.apply_scenario("server_error")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: VALID_COOKIE}
    )
    result = await advance_flow(hass, result)

    assert result["errors"] == {"base": "cannot_connect"}
    assert "could not be reached" in result["description_placeholders"]["log"]


async def test_second_entry_for_the_same_account_gets_a_suffix(
    hass: Any, starlink: Cloud
) -> None:
    """Adding the same account twice is allowed and the titles stay distinct."""
    for _ in range(2):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_COOKIE: VALID_COOKIE}
        )
        result = await advance_flow(hass, result)
        assert result["step_id"] == "confirm"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY

    entries = hass.config_entries.async_entries(DOMAIN)
    assert sorted(entry.title for entry in entries) == [ENTRY_TITLE, f"{ENTRY_TITLE} #2"]
    # The unique ids stay distinct, otherwise Home Assistant would replace the
    # first entry when the second one is created.
    assert sorted(entry.unique_id for entry in entries) == [
        ACCOUNT_NUMBER,
        f"{ACCOUNT_NUMBER}#2",
    ]


async def test_options_flow_keeps_the_stored_cookie(hass: Any, config_entry: Any) -> None:
    """An empty options form is a no-op, not a way to erase the credential."""
    before = config_entry.data[CONF_COOKIE]
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_COOKIE: ""}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data[CONF_COOKIE] == before


async def test_options_flow_replaces_the_cookie_and_reloads(
    hass: Any, config_entry: Any
) -> None:
    """A new cookie is stored, written to disk 0600 and the entry polls again."""
    fresh = VALID_COOKIE.replace("access_token_mock", "access_token_rotated")
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_COOKIE: fresh}
    )
    result = await advance_flow(hass, result, manager=hass.config_entries.options)
    assert result["step_id"] == "confirm"
    assert "Integration reloaded" in result["description_placeholders"]["log"]

    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.data[CONF_COOKIE] == fresh
    stored = storage.cookie_path(hass, config_entry.entry_id)
    assert os.path.exists(stored)
    assert os.stat(stored).st_mode & 0o777 == 0o600
    with open(stored, encoding="utf-8") as handle:
        assert "access_token_rotated" in handle.read()


async def test_reauth_flow_replaces_the_cookie(hass: Any, config_entry: Any) -> None:
    """The repair/reauth path asks for a cookie and reopens the entry."""
    fresh = VALID_COOKIE.replace("access_token_mock", "access_token_reauth")
    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_COOKIE: fresh}
    )
    result = await advance_flow(hass, result)
    assert result["step_id"] == "reauth_done"
    assert "Integration reloaded" in result["description_placeholders"]["log"]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_COOKIE] == fresh

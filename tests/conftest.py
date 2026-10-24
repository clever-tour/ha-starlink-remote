"""Shared fixtures: Home Assistant wired to the mock Starlink cloud.

Every test that talks to "Starlink" is routed into a
:class:`devtools.starlink_mock.Cloud` through ``respx``, so the integration runs
its real code paths (httpx client, cookies, gRPC-Web framing) without a socket
and without an account.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
import respx
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starlink_remote.const import CONF_COOKIE, DOMAIN
from devtools.starlink_mock import Cloud
from devtools.starlink_mock.cloud import ACCOUNT_NUMBER, VALID_COOKIE

pytest_plugins = "pytest_homeassistant_custom_component"

#: Titles/ids the tests reference repeatedly.
ENTRY_TITLE = f"Starlink Remote ({ACCOUNT_NUMBER[-8:]})"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Make ``custom_components.starlink_remote`` load in every test."""
    return


@pytest.fixture(autouse=True)
async def flush_storage_timers(hass: Any) -> AsyncIterator[None]:
    """Let Home Assistant's delayed config-entry write run before teardown.

    Firing a few seconds of clock is enough to flush the store's 1 s write
    timer; without it the plugin fails the test for a lingering timer.
    """
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    yield
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()


@pytest.fixture
def cloud() -> Cloud:
    """Return a healthy mock Starlink account."""
    return Cloud()


@contextmanager
def cloud_router(cloud: Cloud) -> Iterator[Cloud]:
    """Route every httpx request into ``cloud`` while the context is open."""
    with respx.mock(assert_all_called=False) as router:

        def handle(request: httpx.Request) -> httpx.Response:
            status, headers, body = cloud.dispatch(
                request.method,
                request.url.path,
                dict(request.headers),
                request.content,
            )
            return httpx.Response(status, headers=headers, content=body)

        router.route().mock(side_effect=handle)
        yield cloud


@pytest.fixture
def starlink(cloud: Cloud) -> Iterator[Cloud]:
    """Route every httpx request into ``cloud`` for the duration of a test."""
    with cloud_router(cloud) as routed:
        yield routed


async def setup_entry(hass: Any, entry_id: str | None = None) -> MockConfigEntry:
    """Add and set up a config entry, returning it."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=ENTRY_TITLE,
        data={CONF_COOKIE: VALID_COOKIE},
        unique_id=ACCOUNT_NUMBER if entry_id is None else f"{ACCOUNT_NUMBER}-{entry_id}",
        version=3,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
async def config_entry(
    hass: Any, starlink: Cloud
) -> AsyncIterator[MockConfigEntry]:
    """Return a set-up config entry (and a running coordinator)."""
    entry = await setup_entry(hass)
    yield entry
    # Unload before the routing fixture closes, so no poll fires against the
    # real network during teardown.
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def advance_flow(
    hass: Any,
    result: dict[str, Any],
    *,
    manager: Any | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Drain a flow's progress steps and return the next interactive result.

    The integration runs each connection phase as a progress task; Home
    Assistant re-enters the step when a task finishes, so a test has to let the
    loop settle and ask again until it reaches a form, a create or an abort.
    """
    from homeassistant.data_entry_flow import FlowResultType

    pending = (FlowResultType.SHOW_PROGRESS, FlowResultType.SHOW_PROGRESS_DONE)
    manager = manager or hass.config_entries.flow
    for _ in range(limit):
        if result["type"] not in pending:
            return result
        await hass.async_block_till_done()
        # The manager re-enters the step on its own when a progress task
        # finishes. Asking it again once it has already settled would re-run
        # the step (and, for a form, drop the errors it was carrying).
        flow = manager._progress.get(result["flow_id"])
        if flow is not None and flow.cur_step and flow.cur_step["type"] not in pending:
            return flow.cur_step
        result = await manager.async_configure(result["flow_id"])
        await hass.async_block_till_done()
    raise AssertionError(f"flow did not settle: {result}")


def find_entity(
    hass: Any, suffix: str, *, domain: str = "sensor", contains: str | None = None
) -> str:
    """Return the one entity id ending with ``suffix`` (optionally containing ``contains``)."""
    matches = [
        state.entity_id
        for state in hass.states.async_all(domain)
        if state.entity_id.endswith(suffix)
        and (contains is None or contains in state.entity_id)
    ]
    assert matches, f"no {domain} entity ending in {suffix!r}"
    assert len(matches) == 1, f"ambiguous {suffix!r}: {matches}"
    return matches[0]


def find_states(hass: Any, suffix: str, *, domain: str = "sensor") -> list[Any]:
    """Return every state whose entity id ends with ``suffix``."""
    return [
        state
        for state in hass.states.async_all(domain)
        if state.entity_id.endswith(suffix)
    ]


@pytest.fixture
async def unload_entry(hass: Any, config_entry: MockConfigEntry) -> AsyncIterator[None]:
    """Unload the entry after the test so clients and timers are closed."""
    yield
    await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

"""The development cookie file may live outside the source tree."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.starlink_remote.const import DOMAIN
from custom_components.starlink_remote.coordinator import development_cookie_file
from devtools.starlink_mock import Cloud
from devtools.starlink_mock.cloud import ACCOUNT_NUMBER

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/starlink_remote"


def test_default_location_is_next_to_the_component(monkeypatch: Any) -> None:
    """Without the override the historical location is used."""
    monkeypatch.delenv("STARLINK_REMOTE_COOKIE_FILE", raising=False)
    assert Path(development_cookie_file()) == COMPONENT / "cookie.txt"


def test_env_override_points_outside_the_tree(monkeypatch: Any, tmp_path: Path) -> None:
    """The development environment keeps its cookie out of the repository."""
    target = tmp_path / "cookie.txt"
    monkeypatch.setenv("STARLINK_REMOTE_COOKIE_FILE", str(target))
    assert development_cookie_file() == str(target)


async def test_cookie_from_the_override_authenticates(
    hass: Any, starlink: Cloud, tmp_path: Path, monkeypatch: Any
) -> None:
    """An entry without a cookie falls back to the file the env var names."""
    cookie_file = tmp_path / "dev-cookie.txt"
    cookie_file.write_text(
        f"starlink.com.account_number={ACCOUNT_NUMBER}; "
        "Starlink.Com.Sso=from_outside; Starlink.Com.Access.V1=from_outside"
    )
    monkeypatch.setenv("STARLINK_REMOTE_COOKIE_FILE", str(cookie_file))

    entry = MockConfigEntry(
        domain=DOMAIN, title="dev", data={}, unique_id=f"{ACCOUNT_NUMBER}-dev", version=3
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    # Discovery only succeeds when the mock accepted the session.
    assert coordinator.discovered_ids
    stored = Path(hass.config.path(".storage"))
    assert (stored / "starlink-remote-cookie-storage" / entry.entry_id / "cookie.txt").exists()

    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

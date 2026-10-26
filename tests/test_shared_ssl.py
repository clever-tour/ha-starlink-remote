"""The integration must not reuse Home Assistant's shared SSL context.

httpx sets ALPN on the SSL context it is given. Passing
``homeassistant.util.ssl.get_default_context()`` therefore rewrote that shared
context to advertise h2, and aiohttp - which uses the same context - then
negotiated HTTP/2 against servers it cannot parse ("Bad status line" with binary
frames). Each client must own its context.
"""
from __future__ import annotations

from pathlib import Path

from custom_components.starlink_remote.flow_log import CookieProbe

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components/starlink_remote"


def test_component_does_not_touch_the_shared_ssl_context() -> None:
    """No module may pass Home Assistant's shared context to httpx."""
    for path in COMPONENT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "get_default_context" not in text, path.name


def test_probe_client_uses_its_own_ssl_context() -> None:
    """The probe's client must not share HA's context object."""
    from homeassistant.util.ssl import get_default_context

    probe = CookieProbe("Starlink.Com.Sso=test; starlink.com.account_number=1")
    try:
        transport = probe.client._transport
        pool = getattr(transport, "_pool", None)
        context = getattr(pool, "_ssl_context", None)
        assert context is not None
        assert context is not get_default_context()
    finally:
        probe.close()

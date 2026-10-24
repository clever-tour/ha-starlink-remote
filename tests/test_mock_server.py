"""The mock cloud over a socket, as the manual dev setup runs it."""
from __future__ import annotations

import json
import threading
from collections.abc import Iterator

import httpx
import pytest

from devtools.starlink_mock import Cloud
from devtools.starlink_mock.server import CloudServer


@pytest.fixture
def server() -> Iterator[CloudServer]:
    """Run the mock cloud on an ephemeral port."""
    instance = CloudServer(("127.0.0.1", 0), Cloud())
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        yield instance
    finally:
        instance.shutdown()
        instance.server_close()


@pytest.mark.usefixtures("socket_enabled")
def test_health_and_scenario_switch(server: CloudServer) -> None:
    """The control API reports and changes the scenario."""
    base = server.base_url
    assert httpx.get(f"{base}/__health").json()["scenario"] == "healthy"

    response = httpx.post(f"{base}/__scenario", json={"name": "degraded"})
    assert response.status_code == 200
    assert response.json()["scenario"] == "degraded"
    assert httpx.get(f"{base}/__scenario").json()["scenario"] == "degraded"


@pytest.mark.usefixtures("socket_enabled")
def test_mutate_changes_what_the_integration_would_read(server: CloudServer) -> None:
    """A mutation is how a running dev instance is nudged without a restart."""
    base = server.base_url
    assert httpx.post(f"{base}/__mutate", json={"dish": {"bootcount": 99}}).status_code == 200
    assert server.cloud.dish.bootcount == 99

    unknown = httpx.post(f"{base}/__scenario", json={"name": "nonsense"})
    assert unknown.status_code == 400


@pytest.mark.usefixtures("socket_enabled")
def test_starlink_surfaces_need_a_cookie(server: CloudServer) -> None:
    """The account APIs refuse a request without a session, like the real ones."""
    base = server.base_url
    path = "/webagg/v2/accounts/service-lines"

    assert httpx.get(f"{base}{path}").status_code == 401
    with_cookie = httpx.get(
        f"{base}{path}", headers={"cookie": "Starlink.Com.Sso=test"}
    )
    assert with_cookie.status_code == 200
    assert with_cookie.json()["isValid"] is True

    portal = httpx.get(f"{base}/account/home")
    assert portal.status_code == 200
    assert "Router-" in portal.text


@pytest.mark.usefixtures("socket_enabled")
def test_request_log_never_contains_cookie_values(server: CloudServer) -> None:
    """The debugging log records that a cookie was sent, never what it was."""
    base = server.base_url
    httpx.get(f"{base}/webagg/v2/accounts/service-lines", headers={"cookie": "Starlink.Com.Sso=supersecret"})

    entries = httpx.get(f"{base}/__requests").json()["requests"]
    dumped = json.dumps(entries)
    assert entries
    assert entries[-1]["cookie_sent"] is True
    assert "supersecret" not in dumped

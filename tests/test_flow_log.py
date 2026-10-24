"""The staged cookie probe behind the connection log."""
from __future__ import annotations

from custom_components.starlink_remote.flow_log import CONNECT_PHASES, CookieProbe
from devtools.starlink_mock import Cloud
from devtools.starlink_mock.cloud import VALID_COOKIE


def run_probe(cookie: str = VALID_COOKIE) -> CookieProbe:
    """Run every phase of a probe and return it."""
    probe = CookieProbe(cookie)
    try:
        while (phase := probe.next_phase()) is not None:
            probe.run_phase(phase)
    finally:
        probe.close()
    return probe


def test_live_cookie_runs_every_phase(starlink: Cloud) -> None:
    """A working cookie completes the sequence and reports no error."""
    probe = run_probe()

    assert probe.error is None
    assert [result.key for result in probe.results] == list(CONNECT_PHASES)
    assert all(result.ok for result in probe.results)
    assert probe.account == "1234567890"
    assert probe.hardware


def test_render_contains_the_log_but_never_the_cookie(starlink: Cloud) -> None:
    """The dialog text builds on derived facts only."""
    probe = run_probe()
    rendered = probe.render(title="Starlink connection check")

    assert "Cookie parsed" in rendered
    assert "Account API answered" in rendered
    assert "session is live" in rendered
    assert "sso_token_mock" not in rendered
    assert "access_token_mock" not in rendered
    assert VALID_COOKIE not in rendered


def test_refused_session_stops_at_the_failing_phase(starlink: Cloud) -> None:
    """A 401 must not be reported as an empty account (the old behaviour)."""
    starlink.apply_scenario("expired")
    probe = run_probe()

    assert probe.error == "invalid_auth"
    # The later phases build on the account answer, so they must not run.
    assert [result.key for result in probe.results] == ["parse", "portal", "account"]
    assert "refused" in probe.verdict()
    assert probe.render(title="check").count("❌") == 1


def test_account_without_service_lines(starlink: Cloud) -> None:
    """An authenticated, empty account gets its own verdict."""
    starlink.apply_scenario("no_service_lines")
    probe = run_probe()

    assert probe.error == "no_service_lines"
    assert "no Starlink service" in probe.verdict()


def test_unreachable_api(starlink: Cloud) -> None:
    """A 5xx is a connection problem, not an authentication problem."""
    starlink.apply_scenario("server_error")
    probe = run_probe()

    assert probe.error == "cannot_connect"
    assert "could not be reached" in probe.verdict()


def test_phases_are_never_logged_twice(starlink: Cloud) -> None:
    """Re-running a phase (a racing configure request) keeps the first result."""
    probe = CookieProbe(VALID_COOKIE)
    try:
        probe.run_phase("parse")
        probe.run_phase("parse")
        assert [result.key for result in probe.results] == ["parse"]
    finally:
        probe.close()


def test_expired_access_cookie_is_refreshed_during_the_probe(starlink: Cloud) -> None:
    """The dialog also mints a bearer token instead of reporting a dead session."""
    starlink.apply_scenario("expired_access_cookie")
    probe = run_probe()

    assert probe.error is None
    assert all(result.ok for result in probe.results)


def test_probe_does_not_build_a_client_on_the_event_loop() -> None:
    """Constructing the probe is cheap; the client is made in the executor."""
    probe = CookieProbe(VALID_COOKIE)
    assert probe._client is None
    client = probe.client
    assert client is not None and probe._client is client
    probe.close()

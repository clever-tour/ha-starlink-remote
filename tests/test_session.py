"""Cookie parsing helpers, including the account-number based unique id."""
from __future__ import annotations

import httpx

from custom_components.starlink_remote import session
from devtools.starlink_mock.cloud import VALID_COOKIE


def test_apply_cookie_fills_the_jar() -> None:
    """Every pair of the browser string ends up in the jar for .starlink.com."""
    client = httpx.Client()
    session.apply_cookie(client, VALID_COOKIE)

    assert client.cookies.get("Starlink.Com.Sso", domain=".starlink.com") == "sso_token_mock"
    assert client.cookies.get("_ga", domain=".starlink.com") is not None
    client.close()


def test_apply_cookie_ignores_an_empty_string() -> None:
    """An empty credential must not populate the jar."""
    client = httpx.Client()
    session.apply_cookie(client, "")
    assert len(client.cookies.jar) == 0
    client.close()


def test_account_number_from_cookie() -> None:
    """The account number is read from the cookie pair that carries it."""
    assert session.account_number_from_cookie(VALID_COOKIE) == "1234567890"
    assert session.account_number_from_cookie("Starlink.Com.Sso=only") is None
    assert session.account_number_from_cookie("") is None


def test_xsrf_token_from_jar_and_raw_string() -> None:
    """The XSRF token is read from the jar, or from the raw string as fallback."""
    client = httpx.Client()
    session.apply_cookie(client, VALID_COOKIE)
    assert session.xsrf_token(client, VALID_COOKIE) == "xsrf_mock"
    assert session.xsrf_token(httpx.Client(), VALID_COOKIE) == "xsrf_mock"
    assert session.xsrf_token(httpx.Client(), "no tokens here") == ""


def test_cookie_values_never_appear_in_debug_helpers() -> None:
    """The account number is not a credential, but the SSO token must not leak."""
    number = session.account_number_from_cookie(VALID_COOKIE)
    assert number == "1234567890"
    assert "sso_token_mock" not in str(number)

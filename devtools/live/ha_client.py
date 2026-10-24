"""Minimal Home Assistant REST client (stdlib only).

The token is held in memory and never logged: every error message carries the
HTTP status and the path, never the Authorization header.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

#: Endpoints the live checks use.
API_STATUS = "/api/"
API_CONFIG = "/api/config"
API_STATES = "/api/states"
API_ENTRIES = "/api/config/config_entries/entry"
API_DIAGNOSTICS = "/api/diagnostics/config_entry/{entry_id}"


class HaError(RuntimeError):
    """A request failed; the message never contains the token."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class HaClient:
    """Talk to one Home Assistant instance over its REST API."""

    def __init__(self, base_url: str, token: str, *, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def __repr__(self) -> str:  # pragma: no cover - defensive
        """Never show the token in a traceback or a repr."""
        return f"HaClient({self.base_url!r}, token=***)"

    # -- plumbing ----------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        """Return ``(status, decoded body)``; raise only on transport errors."""
        url = f"{self.base_url}{path}"
        data = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self._token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = response.read()
                return response.status, _decode(body)
        except urllib.error.HTTPError as err:
            body = err.read()
            return err.code, _decode(body)
        except urllib.error.URLError as err:
            raise HaError(f"{method} {path} failed: {err.reason}") from None

    def get(self, path: str) -> Any:
        """GET and return the body, raising on a non-2xx status."""
        status, body = self.request("GET", path)
        if status >= 400:
            raise HaError(f"GET {path} -> HTTP {status}: {_summary(body)}", status=status)
        return body

    def post(self, path: str, payload: dict[str, Any] | None = None) -> tuple[int, Any]:
        """POST and return the raw status and body (the flows report 400s)."""
        return self.request("POST", path, payload if payload is not None else {})

    # -- endpoints ---------------------------------------------------------

    def api_status(self) -> dict[str, Any]:
        """Return the ``/api/`` greeting (proves the token works)."""
        return self.get(API_STATUS)

    def config(self) -> dict[str, Any]:
        """Return the instance configuration (version, location, time zone)."""
        return self.get(API_CONFIG)

    def states(self) -> list[dict[str, Any]]:
        """Return every entity state."""
        return self.get(API_STATES)

    def config_entries(self) -> list[dict[str, Any]]:
        """Return the config entries (requires an admin token)."""
        return self.get(API_ENTRIES)

    def entries_for(self, domain: str) -> list[dict[str, Any]]:
        """Return the config entries of one integration."""
        return [
            entry
            for entry in self.config_entries()
            if str(entry.get("domain")) == domain
        ]

    def diagnostics(self, entry_id: str) -> dict[str, Any]:
        """Download the diagnostics of one config entry."""
        return self.get(API_DIAGNOSTICS.format(entry_id=entry_id))

    def starlink_states(self, domain: str = "starlink_remote") -> list[dict[str, Any]]:
        """Return the entities that belong to the integration."""
        return [
            state
            for state in self.states()
            if str(state.get("entity_id", "")).startswith(
                ("sensor.", "binary_sensor.", "button.", "event.")
            )
            and state.get("attributes", {}).get("friendly_name")
            and str(state.get("entity_id", "")).split(".", 1)[1].startswith("starlink")
        ]


def _decode(body: bytes) -> Any:
    """Decode a JSON body, falling back to text."""
    if not body:
        return {}
    try:
        return json.loads(body)
    except ValueError:
        return body.decode(errors="replace")[:500]


def _summary(body: Any) -> str:
    """Return a short, credential-free description of an error body."""
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error") or sorted(body)[:5])
    return str(body)[:200]

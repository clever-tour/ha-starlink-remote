"""HTTP server around :class:`~devtools.starlink_mock.cloud.Cloud`.

The integration's endpoints are hard-coded to ``starlink.com``; pointing it at
this server is done through ``STARLINK_REMOTE_DEV_BASE_URL`` (see
``const.py``), which keeps the paths and only swaps scheme, host and port.

Besides the Starlink surfaces, the server exposes a small control API so a
running dev instance can be driven without a restart:

* ``GET  /__health``    - liveness probe
* ``GET  /__scenario``  - current scenario and the ones available
* ``POST /__scenario``  - ``{"name": "degraded"}`` to switch
* ``POST /__mutate``    - patch dish/router/usage fields
* ``GET  /__requests``  - what the integration asked for, without cookies
* ``POST /__reset``     - back to the starting state

``POST /__mutate`` takes ``{"dish": {...}, "router": {...}, "usage_gb": 4.2,
"outages": [...]}`` and applies the attributes to the live state, which is how
a reboot or a Wi-Fi client change is provoked by hand.
"""
from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from .cloud import SCENARIOS, Cloud

_LOGGER = logging.getLogger("starlink_mock")


class CloudServer(ThreadingHTTPServer):
    """Threading HTTP server that owns one :class:`Cloud`."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], cloud: Cloud | None = None) -> None:
        """Bind the server and attach the cloud it answers from."""
        self.cloud = cloud or Cloud()
        super().__init__(address, _Handler)

    @property
    def base_url(self) -> str:
        """Return the URL the integration should be pointed at."""
        host, port = self.server_address[:2]
        return f"http://{host}:{port}"


class _Handler(BaseHTTPRequestHandler):
    """Dispatch requests to the cloud, or to the control API."""

    server: CloudServer
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        """Handle a GET."""
        self._handle("GET")

    def do_POST(self) -> None:
        """Handle a POST."""
        self._handle("POST")

    def do_PUT(self) -> None:
        """Handle a PUT."""
        self._handle("PUT")

    def do_DELETE(self) -> None:
        """Handle a DELETE."""
        self._handle("DELETE")

    # -- plumbing ----------------------------------------------------------

    def _handle(self, method: str) -> None:
        """Read the body, hand it to the cloud and write the answer."""
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        path = self.path.split("?", 1)[0]

        if path.startswith("/__"):
            status, headers, payload = self._control(method, path, body)
        else:
            status, headers, payload = self.server.cloud.dispatch(
                method, path, dict(self.headers), body
            )
            _LOGGER.info("%s %s -> %s", method, path, status)

        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _control(
        self, method: str, path: str, body: bytes
    ) -> tuple[int, dict[str, str], bytes]:
        """Answer the ``/__`` control API."""
        cloud = self.server.cloud
        if path == "/__health":
            return _json(200, {"status": "ok", "scenario": cloud.scenario})
        if path == "/__scenario":
            if method == "POST":
                try:
                    name = json.loads(body or b"{}").get("name", "")
                except ValueError:
                    return _json(400, {"error": "body must be JSON"})
                if name not in SCENARIOS:
                    return _json(
                        400,
                        {"error": f"unknown scenario {name!r}", "scenarios": list(SCENARIOS)},
                    )
                cloud.apply_scenario(name)
                _LOGGER.info("scenario switched to %s", name)
            return _json(200, {"scenario": cloud.scenario, "scenarios": list(SCENARIOS)})
        if path == "/__mutate" and method == "POST":
            try:
                patch = json.loads(body or b"{}")
            except ValueError:
                return _json(400, {"error": "body must be JSON"})
            return _json(200, {"applied": _apply_patch(cloud, patch)})
        if path == "/__requests":
            return _json(200, {"requests": [item.as_dict() for item in cloud.requests]})
        if path == "/__reset" and method == "POST":
            cloud.requests.clear()
            return _json(200, {"reset": True})
        return _json(404, {"error": "unknown control endpoint"})

    def log_message(self, fmt: str, *args: Any) -> None:
        """Route the default access log into the module logger."""
        _LOGGER.debug("%s - %s", self.address_string(), fmt % args)


def _apply_patch(cloud: Cloud, patch: dict[str, Any]) -> list[str]:
    """Apply a mutation payload to the cloud, returning what changed."""
    changed: list[str] = []
    for section in ("dish", "router"):
        values = patch.get(section)
        if not isinstance(values, dict):
            continue
        target = getattr(cloud, section)
        for key, value in values.items():
            if hasattr(target, key):
                setattr(target, key, value)
                changed.append(f"{section}.{key}")
    if "usage_gb" in patch:
        cloud.usage_gb = float(patch["usage_gb"])
        changed.append("usage_gb")
    if isinstance(patch.get("outages"), list):
        cloud.outages = patch["outages"]
        changed.append("outages")
    return changed


def _json(status: int, payload: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
    """Return a JSON response tuple."""
    return status, {"content-type": "application/json"}, json.dumps(payload).encode()


def serve_forever(
    host: str = "127.0.0.1", port: int = 8787, scenario: str = "healthy"
) -> CloudServer:
    """Start the server on a background thread and return it."""
    server = CloudServer((host, port), Cloud(scenario))
    thread = threading.Thread(
        target=server.serve_forever, name="starlink-mock", daemon=True
    )
    thread.start()
    _LOGGER.info("mock Starlink cloud on %s (scenario %s)", server.base_url, scenario)
    return server

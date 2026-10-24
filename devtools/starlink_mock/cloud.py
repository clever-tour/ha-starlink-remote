"""Deterministic stand-in for the Starlink cloud.

Everything the integration polls is generated from the mutable state on a
:class:`Cloud` instance, so a test (or a running dev instance) can change one
number and watch the integration react: bump ``cloud.dish.bootcount`` and the
next poll reports a reboot, flip ``cloud.scenario`` and the session expires.

The class is transport agnostic: :meth:`Cloud.dispatch` takes a method, a path,
headers and a body and returns status, headers and body. ``server.py`` puts it
on a socket, the test suite feeds it to ``httpx`` through ``respx``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from . import grpc

#: Scenarios the mock can play. ``healthy`` is the default.
SCENARIOS = (
    "healthy",
    "expired",
    "no_service_lines",
    "server_error",
    "disabled",
    "bypassed_router",
    "zero_usage_total",
    "degraded",
    "usage_fallback_telemetry",
    "usage_fallback_export",
    "multi_service_line",
    "router_power",
    "expired_access_cookie",
)

#: Account number the mock acknowledges (it goes into the config entry id).
ACCOUNT_NUMBER = "1234567890"

#: Poster ids, spelled the way the portal spells them.
TERMINAL_UUID = "01020304-0506-0708-090a-0b0c0d0e0f10"
#: The account API reports the same terminal under its uuid.
TERMINAL_ID = TERMINAL_UUID
ROUTER_ID = "0a1b2c3d4e5f6a7b8c9d0e0f"

#: Bearer token the mock mints from a live session.
BEARER_TOKEN = "mock-bearer-token-0123456789abcdef"

#: A syntactically valid browser cookie the integration accepts as live.
VALID_COOKIE = (
    f"_ga=GA1.1.1111111111.1727000000; "
    f"starlink.com.account_number={ACCOUNT_NUMBER}; "
    f"Starlink.Com.Sso=sso_token_mock; "
    f"Starlink.Com.Access.V1=access_token_mock; "
    f"XSRF-TOKEN=xsrf_mock"
)

_AUTH_FAILURE_BODY = {"error": "authenticated_user_required"}


@dataclass
class RequestRecord:
    """One request the mock answered, kept for assertions and debugging."""

    method: str
    path: str
    cookie_sent: bool
    user_agent: str = ""
    body_size: int = 0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly view (no cookie values, ever)."""
        return {
            "method": self.method,
            "path": self.path,
            "cookie_sent": self.cookie_sent,
            "user_agent": self.user_agent,
            "body_size": self.body_size,
        }


@dataclass
class DishState:
    """What the mock dish reports."""

    uptime_s: int = 86_400
    bootcount: int = 7
    downlink_bps: int = 184_000_000
    uplink_bps: int = 21_500_000
    ping_ms: float = 31.2
    obstruction: float = 0.0042
    azimuth: float = 187.5
    tilt: float = 12.4
    disablement_code: str = "OKAY"
    stow_requested: bool = False
    #: Number of per-second power samples the dish reports in its history.
    power_samples: int = 900
    hardware: str = "rev4_prod1"
    software: str = "2026.09.12.mr12345"
    alerts: dict[str, bool] = field(default_factory=dict)


@dataclass
class RouterState:
    """What the mock router reports, on gRPC and in the account telemetry."""

    uptime_s: int = 172_800
    clients: int = 4
    clients_2ghz: int = 2
    clients_5ghz: int = 2
    clients_ethernet: int = 0
    bypassed: bool = False
    ping_ms: float = 34.0
    hardware: str = "v2"
    software: str = "2026.09.01.mr54321"
    wan_rx_bytes: int = 8_589_934_592
    wan_tx_bytes: int = 1_073_741_824
    poe_power: float | None = None
    alerts: list[str] = field(default_factory=list)


class Cloud:
    """A fake Starlink account, portal and device fleet."""

    def __init__(
        self,
        scenario: str = "healthy",
        *,
        account_number: str = ACCOUNT_NUMBER,
        usage_gb: float = 12.34,
        daily_gb: list[float] | None = None,
    ) -> None:
        """Create a healthy account unless ``scenario`` says otherwise."""
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; expected one of {SCENARIOS}")
        self.scenario = scenario
        self.account_number = account_number
        self.account_reference_id = "acct-ref-0001"
        self.service_line_number = "SL-0001"
        self.dish = DishState()
        self.router = RouterState()
        self.usage_gb = usage_gb
        self.daily_gb = daily_gb if daily_gb is not None else [1.2, 0.8, 2.4, 0.4, 3.1]
        self.outages: list[dict[str, Any]] = []
        self.requests: list[RequestRecord] = []
        self._rotate = 0
        self.apply_scenario(scenario)

    # -- scenario control --------------------------------------------------

    def apply_scenario(self, scenario: str) -> None:
        """Switch to ``scenario`` and reset the state it implies."""
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; expected one of {SCENARIOS}")
        self.scenario = scenario
        # Healthy defaults first, so switching back from a scenario cleans up.
        self.dish = DishState()
        self.router = RouterState()
        self.outages = []

        if scenario == "disabled":
            # The dish is switched off by the account, not by a stow: that is
            # what the API expresses through the disablement code.
            self.dish.disablement_code = "NO_ACTIVE_ACCOUNT"
            self.dish.stow_requested = True
            self.dish.uptime_s = 3_600
        elif scenario == "bypassed_router":
            self.router.bypassed = True
            self.router.clients = 0
            self.router.clients_2ghz = 0
            self.router.clients_5ghz = 0
        elif scenario == "zero_usage_total":
            # A cycle whose total is zero but whose buckets carry usage: the
            # integration has to fall back to the per-bucket/daily figures.
            self.usage_gb = 0.0
        elif scenario == "router_power":
            # A router that powers the dish reports PoE stats; a bypassed one
            # (the default) does not.
            self.router.bypassed = False
            self.router.poe_power = 48.5

        elif scenario in ("usage_fallback_telemetry", "usage_fallback_export"):
            # The annotated aggregate refuses this account; the fallbacks have
            # to carry the figure (see SCENARIO_USAGE_BYTES below).
            self.usage_gb = 0.0

        elif scenario == "degraded":
            self.dish.ping_ms = 148.0
            self.dish.obstruction = 0.37
            self.dish.downlink_bps = 12_000_000
            self.dish.alerts = {"thermal_throttle": True, "slow_ethernet_speeds": True}
            self.outages = [
                {"cause": "OBSTRUCTED", "start_ns": 1_700_000_000_000_000_000, "duration_ns": 42_000_000_000},
                {"cause": "NO_SATS", "start_ns": 1_700_000_100_000_000_000, "duration_ns": 61_000_000_000},
            ]

    # -- payloads ----------------------------------------------------------

    @property
    def terminal_target(self) -> str:
        """Return the target id the integration derives for the dish."""
        return f"ut{self.dish_target}"

    @property
    def dish_target(self) -> str:
        """Return the terminal id without the ``ut`` prefix."""
        return TERMINAL_UUID

    @property
    def router_target(self) -> str:
        """Return the target id the integration derives for the router."""
        return f"Router-{ROUTER_ID}"

    def portal_home(self) -> str:
        """Return the account page, ids and all.

        The integration scrapes hardware ids out of this markup, so the ids
        have to be spelled exactly like the portal spells them.
        """
        if self.scenario == "expired":
            return _SIGN_IN_SHELL
        return (
            "<!doctype html><html><head><title>Starlink</title></head><body>"
            f'<p>Router-{ROUTER_ID}</p>'
            f'<p>ut{self.dish_target}</p>'
            '<script type="application/json" id="__NEXT_DATA__">'
            f'{{"props":{{"devices":["{self.dish_target}","Router-{ROUTER_ID}"]}},"utc":"'
            f'{datetime.now(UTC).isoformat()}"}}'
            "</script></body></html>"
        )

    def service_lines(self) -> dict[str, Any]:
        """Return the webagg service-lines payload."""
        results: list[dict[str, Any]] = []
        if self.scenario == "multi_service_line":
            # A second line without hardware: it only contributes usage.
            results.append(
                {
                    "accountReferenceId": "acct-ref-0002",
                    "serviceLineNumber": "SL-0002",
                    "isActive": True,
                    "userTerminals": [],
                }
            )
        if self.scenario != "no_service_lines":
            results.append(
                {
                    "accountReferenceId": self.account_reference_id,
                    "serviceLineNumber": self.service_line_number,
                    "isActive": True,
                    "userTerminals": [
                        {
                            "userTerminalId": TERMINAL_ID,
                            "userTerminalUuid": self.dish_target,
                            "routers": [
                                {
                                    "routerId": ROUTER_ID,
                                    "routerHardwareVersion": self.router.hardware,
                                    "routerSoftwareVersion": self.router.software,
                                }
                            ],
                        }
                    ],
                }
            )
        return {"isValid": True, "content": {"results": results}}

    def data_usage(self, path: str = "") -> dict[str, Any]:
        """Return the annotated data-usage payload for the current cycle."""
        total = 1.5 if "SL-0002" in path else self.usage_gb
        today = datetime.now(UTC)
        start = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = (start + timedelta(days=32)).replace(day=1)
        cycle = {
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "totalAmountGB": total,
            "dataUsageSummaryLines": [
                {
                    "dataBucketIndex": 0,
                    "usageLimitGB": 50,
                    "usageGB": total,
                }
            ],
            "dailyData": [[value] for value in self.daily_gb],
        }
        return {
            "content": {
                "dataBuckets": [{"index": 0, "name": "Priority", "usageLimitGB": 50}],
                "billingCyclesAnnotated": [cycle],
            }
        }

    def _export_response(self) -> tuple[int, dict[str, str], bytes]:
        """Return the data-block CSV export.

        The consumed column only exists for the export scenario: the real file
        carries capacity columns for most accounts.
        """
        if self.scenario != "usage_fallback_export":
            body = "AccountNumber,DataBlockType,TotalBlockCapacityGB\n"
            return 200, {"content-type": "text/csv"}, body.encode()
        body = (
            "AccountNumber,DataBlockType,TotalBlockConsumedGB,TotalBlockCapacityGB\n"
            f"{self.account_number},priority,3.5,50\n"
            f"{self.account_number},priority,1.25,50\n"
        )
        return 200, {"content-type": "text/csv"}, body.encode()

    def telemetry(self) -> dict[str, Any]:
        """Return the account telemetry snapshot (router client counts)."""
        columns = [
            "DeviceType",
            "DeviceId",
            "Clients",
            "Clients2Ghz",
            "Clients5Ghz",
            "ClientsEth",
            "WanRxBytes",
            "WanTxBytes",
            "WifiIsBypassed",
            "WifiHardwareVersion",
            "WifiSoftwareVersion",
            "ActiveAlerts",
        ]
        row = [
            "Router",
            f"Router-{ROUTER_ID}",
            self.router.clients,
            self.router.clients_2ghz,
            self.router.clients_5ghz,
            self.router.clients_ethernet,
            self.router.wan_rx_bytes,
            self.router.wan_tx_bytes,
            self.router.bypassed,
            self.router.hardware,
            self.router.software,
            list(self.router.alerts),
        ]
        payload: dict[str, Any] = {
            "data": {
                "columnNamesByDeviceType": {"Router": columns},
                "values": [row],
            }
        }
        if self.scenario == "usage_fallback_telemetry":
            # Account-level byte counters, the second data-usage source.
            payload["data"]["columnNamesByDeviceType"]["Data"] = [
                "DeviceType",
                "DeviceId",
                "BillingDayOfMonth",
                "DownlinkBytes",
                "UplinkBytes",
                "ProductId",
            ]
            payload["data"]["values"].append(
                [
                    "Data",
                    f"ACC-{self.account_number}",
                    12,
                    8 * 1024**3,
                    1024**3,
                    "residential",
                ]
            )
        return payload

    # -- routing -----------------------------------------------------------

    def dispatch(
        self,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> tuple[int, dict[str, str], bytes]:
        """Answer one request: ``(status, headers, body)``.

        Paths are matched on their suffix so the same mock answers whether it
        sits at ``http://127.0.0.1:8787`` (dev server) or is reached through
        ``respx`` at the real ``api.starlink.com`` URLs.
        """
        headers = {key.lower(): value for key, value in (headers or {}).items()}
        route = _route(path)
        self.requests.append(
            RequestRecord(
                method=method,
                path=path,
                cookie_sent="Starlink.Com.Sso=" in headers.get("cookie", ""),
                user_agent=headers.get("user-agent", ""),
                body_size=len(body),
            )
        )

        if route == "unknown":
            return 404, {"content-type": "text/plain"}, b"not found"

        if route == "portal":
            return self._portal_response()

        cookie = headers.get("cookie", "")
        if self.scenario == "expired" or "Starlink.Com.Sso" not in cookie:
            return _json_response(401, _AUTH_FAILURE_BODY)

        if self.scenario == "server_error":
            return 503, {"content-type": "text/plain"}, b"upstream unavailable"

        if route == "auth":
            return _json_response(200, {"authenticated": True, "user": "mock-user"})
        if route == "token_refresh":
            return _json_response(
                200,
                {
                    "accessToken": BEARER_TOKEN,
                    "expiresIn": 3600,
                    "tokenType": "Bearer",
                },
            )
        # The cookie's access token can be stale; only the minted bearer works.
        if (
            self.scenario == "expired_access_cookie"
            and route in ("service_lines", "data_usage", "telemetry", "usage_export", "grpc")
            and headers.get("authorization") != f"Bearer {BEARER_TOKEN}"
        ):
            return _json_response(401, {"error": "token_expired"})
        if route == "service_lines":
            return _json_response(200, self.service_lines())
        if route == "usage_export":
            return self._export_response()
        if route == "data_usage":
            if self.scenario in ("usage_fallback_telemetry", "usage_fallback_export"):
                return _json_response(404, {"error": "not_found"})
            return _json_response(200, self.data_usage(path))
        if route == "telemetry":
            return _json_response(200, self.telemetry())
        if route == "grpc":
            return self._grpc_response(body)
        return 404, {"content-type": "text/plain"}, b"not found"

    def _portal_response(self) -> tuple[int, dict[str, str], bytes]:
        """Return the account page, rotating a session cookie like the portal."""
        self._rotate += 1
        headers = {
            "content-type": "text/html; charset=utf-8",
            # No Domain attribute: the cookie belongs to the host that set it,
            # which is what the httpx jar checks against the request host.
            "set-cookie": (
                f"Starlink.Com.Access.V1=rotated_access_{self._rotate}; Path=/; HttpOnly"
            ),
            "cache-control": "no-store",
        }
        return 200, headers, self.portal_home().encode()

    def _grpc_response(self, body: bytes) -> tuple[int, dict[str, str], bytes]:
        """Answer a gRPC-Web ``Request`` with the matching device message."""
        try:
            request = grpc.unframe(body)
        except Exception:
            return 400, {"content-type": "text/plain"}, b"malformed frame"

        target = request.target_id or ""
        message_type = request.WhichOneof("request")
        if target.startswith("ut"):
            if message_type == "get_status":
                dish = self.dish
                return _grpc_response(
                    grpc.dish_status(
                        target_id=target,
                        hardware=dish.hardware,
                        software=dish.software,
                        bootcount=dish.bootcount,
                        uptime_s=dish.uptime_s,
                        downlink_bps=dish.downlink_bps,
                        uplink_bps=dish.uplink_bps,
                        ping_ms=dish.ping_ms,
                        obstruction=dish.obstruction,
                        azimuth=dish.azimuth,
                        tilt=dish.tilt,
                        disablement_code=dish.disablement_code,
                        stow_requested=dish.stow_requested,
                        alerts=dish.alerts,
                    )
                )
            if message_type == "get_history":
                return _grpc_response(
                    grpc.dish_history(outages=self.outages, power_samples=self.dish.power_samples)
                )
        else:
            if message_type == "get_status":
                return _grpc_response(
                    grpc.wifi_status(
                        target_id=target,
                        hardware=self.router.hardware,
                        software=self.router.software,
                        uptime_s=self.router.uptime_s,
                        ping_ms=self.router.ping_ms,
                        poe_power=self.router.poe_power,
                    )
                )
            if message_type == "get_history":
                return _grpc_response(grpc.wifi_history())

        # Reboot/stow commands: the real API answers with the response message
        # matching the request; only the HTTP status is read here.
        return 200, _GRPC_HEADERS, grpc.frame(grpc.device_pb2.Response())


_GRPC_HEADERS = {"content-type": "application/grpc-web+proto"}

_SIGN_IN_SHELL = (
    "<!doctype html><html><head><title>Sign in to Starlink</title></head>"
    "<body><h1>Sign in</h1></body></html>"
)


def _route(path: str) -> str:
    """Map a request path onto one of the mock's surfaces."""
    if path.endswith("/account/home") or path in ("/account/home", "/"):
        return "portal"
    if "auth-rp/auth/user" in path:
        return "auth"
    if "auth/auth/refresh-token" in path:
        return "token_refresh"
    if "data-usage/export" in path:
        return "usage_export"
    if "webagg/v2/accounts/service-lines" in path:
        return "service_lines"
    if "telemetryagg/" in path and "data-usage" in path:
        return "data_usage"
    if "device-data/cache/v1/telemetry" in path:
        return "telemetry"
    if grpc.GRPC_PATH in path:
        return "grpc"
    if re.search(r"/api/SpaceX\.API\.Device\.Device/", path):
        return "grpc"
    return "unknown"


def _json_response(status: int, payload: dict[str, Any]) -> tuple[int, dict[str, str], bytes]:
    """Return a JSON response tuple."""
    return status, {"content-type": "application/json"}, json.dumps(payload).encode()


def _grpc_response(body: bytes) -> tuple[int, dict[str, str], bytes]:
    """Return a gRPC-Web response tuple."""
    return 200, dict(_GRPC_HEADERS), body

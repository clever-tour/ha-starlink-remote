"""gRPC-Web framing and protobuf responses for the mock cloud.

The integration tunnels ``spacex.api.device`` protobufs through the
gRPC-Web endpoint: a 5-byte prefix (compression flag + big-endian length)
followed by the serialized ``Response``. Only the messages the integration
actually reads are built here.
"""
from __future__ import annotations

import struct
from typing import Any

from custom_components.starlink_remote.spacex.api.device import (
    device_pb2,
    dish_pb2,
    wifi_pb2,
    wifi_util_pb2,
)
from custom_components.starlink_remote.spacex.api.device.common_pb2 import DeviceInfo, DeviceState
from custom_components.starlink_remote.spacex.api.device.wifi_util_pb2 import PoeStats

#: Service name the integration posts to, also used to recognise the request.
GRPC_PATH = "/api/SpaceX.API.Device.Device/Handle"


def _varint(value: int) -> bytes:
    """Encode a protobuf varint."""
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _field(number: int, payload: bytes) -> bytes:
    """Encode one length-delimited protobuf field."""
    return _varint((number << 3) | 2) + _varint(len(payload)) + payload


def frame(message: Any) -> bytes:
    """Wrap a protobuf message in a gRPC-Web data frame."""
    payload = message.SerializeToString()
    return b"\x00" + len(payload).to_bytes(4, "big") + payload


def unframe(body: bytes) -> device_pb2.Request:
    """Return the ``Request`` carried by a gRPC-Web data frame."""
    length = int.from_bytes(body[1:5], "big")
    request = device_pb2.Request()
    request.ParseFromString(body[5 : 5 + length])
    return request


def device_info(
    device_id: str, hardware: str, software: str, bootcount: int = 7
) -> DeviceInfo:
    """Build the ``DeviceInfo`` block both device types report."""
    return DeviceInfo(
        id=device_id,
        hardware_version=hardware,
        software_version=software,
        bootcount=bootcount,
        country_code="DE",
    )


def dish_status(
    *,
    target_id: str,
    hardware: str = "rev4_prod1",
    software: str = "2026.09.12.mr12345",
    bootcount: int = 7,
    uptime_s: int = 86400,
    downlink_bps: int = 184_000_000,
    uplink_bps: int = 21_500_000,
    ping_ms: float = 31.2,
    obstruction: float = 0.0042,
    azimuth: float = 187.5,
    tilt: float = 12.4,
    disablement_code: str = "OKAY",
    stow_requested: bool = False,
    alerts: dict[str, bool] | None = None,
) -> bytes:
    """Return a framed ``dish_get_status`` response."""
    response = device_pb2.Response(
        dish_get_status=dish_pb2.DishGetStatusResponse(
            device_info=device_info(target_id, hardware, software, bootcount),
            device_state=DeviceState(uptime_s=uptime_s),
            downlink_throughput_bps=downlink_bps,
            uplink_throughput_bps=uplink_bps,
            pop_ping_latency_ms=ping_ms,
            pop_ping_drop_rate=0.0,
            obstruction_stats=dish_pb2.DishObstructionStats(
                currently_obstructed=obstruction > 0.5,
                fraction_obstructed=obstruction,
                time_obstructed=0.0001,
                valid_s=86400,
            ),
            boresight_azimuth_deg=azimuth,
            alignment_stats=dish_pb2.AlignmentStats(tilt_angle_deg=tilt),
            disablement_code=disablement_code,
            alerts=dish_pb2.DishAlerts(**(alerts or {})),
            stow_requested=stow_requested,
            gps_stats=dish_pb2.DishGpsStats(gps_valid=True, gps_sats=14),
            is_snr_above_noise_floor=True,
        )
    )
    return frame(response)


def dish_history(
    *,
    outages: list[dict[str, Any]] | None = None,
    power_samples: int = 0,
    power_watts: float = 18.0,
) -> bytes:
    """Return a framed ``dish_get_history`` response.

    ``power_samples`` adds the per-second power series newer firmware reports
    (900 values = the 15-minute window the app averages). The field number is
    not in the shipped schema; the integration recognises it by shape, exactly
    as it has to in production.
    """
    response = device_pb2.Response(
        dish_get_history=dish_pb2.DishGetHistoryResponse(
            current=3,
            pop_ping_drop_rate=[0.0, 0.0, 0.002],
            pop_ping_latency_ms=[31.0, 30.5, 33.2],
            downlink_throughput_bps=[184_000_000, 170_000_000],
            uplink_throughput_bps=[21_000_000, 20_000_000],
            outages=[
                dish_pb2.DishOutage(
                    cause=row.get("cause", "UNKNOWN"),
                    start_timestamp_ns=row.get("start_ns", 0),
                    duration_ns=row.get("duration_ns", 0),
                    did_switch=row.get("did_switch", False),
                )
                for row in outages or []
            ],
        )
    )
    if power_samples:
        inner = response.dish_get_history.SerializeToString()
        values = [power_watts + ((index % 7) - 3) * 0.4 for index in range(power_samples)]
        inner += _field(1010, struct.pack(f"<{len(values)}f", *values))
        number = device_pb2.Response.DESCRIPTOR.fields_by_name["dish_get_history"].number
        return _frame_raw(_field(number, inner))
    return frame(response)


def _frame_raw(payload: bytes) -> bytes:
    """Frame raw protobuf bytes as a gRPC-Web data frame."""
    return b"\x00" + len(payload).to_bytes(4, "big") + payload


def wifi_status(
    *,
    target_id: str,
    hardware: str = "v2",
    software: str = "2026.09.01.mr54321",
    uptime_s: int = 172800,
    ping_ms: float = 34.0,
    clients: list[dict[str, Any]] | None = None,
    poe_power: float | None = None,
) -> bytes:
    """Return a framed ``wifi_get_status`` response.

    ``clients`` is empty on purpose by default: the real api_version 129
    returns no client list, and the integration falls back to the account
    telemetry for the counts.
    """
    response = device_pb2.Response(
        wifi_get_status=wifi_pb2.WifiGetStatusResponse(
            device_info=device_info(target_id, hardware, software),
            device_state=DeviceState(uptime_s=uptime_s),
            pop_ping_latency_ms=ping_ms,
            pop_ping_drop_rate=0.0,
            poe_stats=(
                PoeStats(poe_state=wifi_util_pb2.POE_STATE_ON, poe_power=poe_power)
                if poe_power is not None
                else PoeStats()
            ),
            clients=[
                wifi_pb2.WifiClient(
                    name=row.get("name", "device"),
                    mac_address=row.get("mac", "00:00:00:00:00:00"),
                    ip_address=row.get("ip", "192.168.1.2"),
                )
                for row in clients or []
            ],
        )
    )
    return frame(response)


def wifi_history() -> bytes:
    """Return a framed ``wifi_get_history`` response."""
    response = device_pb2.Response(
        wifi_get_history=wifi_pb2.WifiGetHistoryResponse(
            current=3,
            ping_drop_rate=[0.0, 0.001, 0.0],
            ping_latency_ms=[34.0, 33.5, 35.1],
        )
    )
    return frame(response)

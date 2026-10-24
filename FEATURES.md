# Features

The complete, testable feature set of the integration. It is generated from
the integration's own entity descriptions (`make features`), so it cannot
drift from the code: `make features-check` fails when a feature appears,
disappears or changes shape without this file and `devtools/features/snapshot.json`
being regenerated.

Counts: **21 entities**, **1 buttons**, **8 event types**, **17 flow steps**, **13 mock scenarios**.

## Sensors

| Entity | Devices | Unit | Device class | State class | Category |
| --- | --- | --- | --- | --- | --- |
| Boot Count `bootcount` | dish | - | - | total_increasing | diagnostic |
| Boresight Azimuth `boresight_azimuth` | dish | ° | - | measurement | diagnostic |
| Data Usage (Total) `data_usage_total` | global | GB | data_size | total_increasing | - |
| Downlink Throughput `downlink_throughput` | dish | Mbit/s | data_rate | measurement | - |
| Energy `energy` | dish | kWh | energy | total_increasing | - |
| Last Event `last_event` | dish, router | - | - | - | diagnostic |
| Obstruction Fraction `obstruction_fraction` | dish | % | - | measurement | - |
| Ping Latency `ping_latency` | dish | ms | duration | measurement | - |
| Power `power` | dish, router | W | power | measurement | - |
| Searching Events `searching_events` | dish | - | - | measurement | diagnostic |
| State `state` | dish, router | - | - | - | - |
| Tilt Angle `tilt_angle` | dish | ° | - | measurement | diagnostic |
| Total Outages `total_outages` | dish | - | - | measurement | diagnostic |
| Uplink Throughput `uplink_throughput` | dish | Mbit/s | data_rate | measurement | - |
| Uptime `uptime` | dish, router | h | - | total_increasing | diagnostic |
| WiFi Clients `wifi_clients` | router | - | - | measurement | - |

## Binary sensors

| Entity | Devices | Unit | Device class | State class | Category |
| --- | --- | --- | --- | --- | --- |
| Connected `connected` | dish, router | - | connectivity | - | - |
| GPS Valid `gps_valid` | dish | - | - | - | diagnostic |
| SNR Above Noise Floor `snr_ok` | dish | - | - | - | diagnostic |

## Buttons

| Entity | Devices | Unit | Device class | State class | Category |
| --- | --- | --- | --- | --- | --- |
| Reboot `reboot` | dish, router | - | - | - | - |

## Event entities

| Entity | Devices | Unit | Device class | State class | Category |
| --- | --- | --- | --- | --- | --- |
| Events `events` | dish, router | - | - | - | - |

## Button commands

| Button | Devices | Request field | Protobuf request |
| --- | --- | --- | --- |
| `reboot` | dish, router | `reboot` | `RebootRequest` |

## Event types

| Type | Meaning |
| --- | --- |
| `alert` | a thermal/hardware/account alert turned on |
| `clients_changed` | Wi-Fi client count changed |
| `obstructed` | an obstruction outage appeared in the dish history |
| `outage` | any other outage cause |
| `rebooted` | boot counter increased, or uptime went backwards |
| `searching` | a searching outage appeared in the dish history |
| `state_changed` | the CONNECTED/disablement state changed |
| `update_state_changed` | software update state transition (router failures land here) |

## Flows

- **config**: `confirm`, `connect`, `failed`, `reauth`, `reauth_confirm`, `reauth_done`, `user`
- **options**: `confirm`, `connect`, `failed`, `init`, `user`
- **repair**: `confirm`, `connect`, `failed`, `init`, `user`

## Account and session features

- Auto-discovery of every dish and router on the account (service-lines API + portal scrape).
- Several entries per account, each with its own cookie, storage directory and entities.
- Staged cookie check (`parse`, `portal`, `account`, `lines`, `discover`) rendered as a log in every dialog.
- Session priming and cookie rotation, persisted with mode 0600.
- Expiry detection with a 60 s grace window, a fixable repair issue and a persistent notification.
- Setup, options and re-authentication dialogs; repair fix flow reuses the same check.
- Migration of v1/v2 config entries and of the flat storage layout.
- Diagnostics download with the cookie redacted.

## Account data features

- Data usage of the current billing cycle (GB) with cycle window, plan bucket, limit and per-day series.
- Auto-sensing source: annotated aggregate first, then telemetry byte counters, then the data-block CSV export; the working source is remembered.
- Zero-total fallback to per-bucket lines, then to the daily series.
- Router Wi-Fi client counts per band, WAN counters, bypass flag, versions.
- Dish alerts and outage history; the event platform diffs every poll and carries a readable `summary`.
- A **Last Event** sensor per device exposes the newest event text plus its raw detail (cause, duration, alert, before/after, timestamp).

## Mock scenarios

| Scenario | Entities | What it exercises |
| --- | --- | --- |
| `healthy` | full | steady state: every entity has a value |
| `expired` | none | session refused: repair issue + notification paths |
| `no_service_lines` | full | authenticated account without service lines: hardware still found via the portal page |
| `server_error` | full | upstream 5xx on the APIs: devices known, values unavailable |
| `disabled` | full | non-OKAY disablement code surfaced as the state |
| `bypassed_router` | full | router in bypass mode: zero clients, flag set |
| `zero_usage_total` | full | billing cycle total 0 with per-day usage fallback |
| `usage_fallback_telemetry` | full | aggregate refuses the account: telemetry byte counters used |
| `usage_fallback_export` | full | aggregate refuses the account: data-block CSV used |
| `multi_service_line` | full | two service lines: usage summed across both |
| `expired_access_cookie` | full | access cookie expired: bearer token minted and retried |
| `router_power` | full | router reports PoE power draw (non-bypassed kit) |
| `degraded` | full | outages, alerts and poor link figures |

## How the features are verified

| Area | Test |
| --- | --- |
| config_flow | `tests/test_config_flow.py` |
| coordinator | `tests/test_coordinator.py` |
| entities | `tests/test_entities.py` |
| events | `tests/test_event.py` |
| probe/log | `tests/test_flow_log.py` |
| storage | `tests/test_storage.py` |
| diagnostics | `tests/test_entities.py::test_diagnostics_redacts_the_cookie` |
| package | `tests/test_package.py` |
| hygiene | `tests/test_repo_hygiene.py` |
| mock server | `tests/test_mock_server.py` |
| contract | `tests/test_feature_contract.py` |

Every iteration:

```bash
make test            # features are exercised against the mock cloud
make features-check  # this file and the snapshot match the code
make live-features   # optional: compare the test instance against the contract
```

## Known limitations

- `Searching Events` counts cause `SEARCHING`, which the protobuf enum does not use; the dish reports `NO_SATS`.
- `GPS Valid` / `SNR Above Noise Floor` stay `unknown` when the firmware omits those fields.
- Routers expose no client list over gRPC on api_version 129; counts come from account telemetry.
- Button and event entities have no state until pressed/fired (Home Assistant semantics).

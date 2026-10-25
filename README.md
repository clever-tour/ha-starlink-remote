# Starlink Remote for Home Assistant

A Home Assistant integration for remote monitoring and control of Starlink hardware through the official SpaceX consumer cloud API.

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![HACS Action](https://github.com/clever-tour/ha-starlink-remote/actions/workflows/hacs.yml/badge.svg)](https://github.com/clever-tour/ha-starlink-remote/actions/workflows/hacs.yml)
[![Validate with hassfest](https://github.com/clever-tour/ha-starlink-remote/actions/workflows/hassfest.yml/badge.svg)](https://github.com/clever-tour/ha-starlink-remote/actions/workflows/hassfest.yml)

**Topics:** `home-assistant`, `hacs`, `integration`, `starlink`, `remote-monitoring`

**Requirements:** Home Assistant 2024.11 or newer · cloud API only (no local dish access required)


> [!IMPORTANT]
> This integration is provided "as-is" and is not affiliated with, endorsed by, or supported by SpaceX or Starlink. It has been primarily tested with the **Starlink Mini (v4)**. Compatibility with older circular or rectangular dishes is expected but not guaranteed.

## Why this integration

- **Config flow, not YAML** - setup, options and re-authentication all run in the UI, and every cookie is tested stage by stage with a readable connection log before it is stored.
- **Repairs instead of silence** - an invalidated session raises a fixable repair issue with the same dialog, so recovery is one click.
- **Diagnostics safe to paste** - the download redacts the cookie, the account tail in the entry title, discovered hardware ids and device identifiers.
- **Translations and stable identities** - entity names come from `strings.json`, unique ids are prefixed with the config entry id, and a migration keeps existing entities and their history when the entry layout changes.
- **Polite to Home Assistant** - no blocking I/O on the event loop (HTTP clients are created in the executor with Home Assistant's preloaded SSL context), one coordinator per account, and a bounded number of requests per poll.
- **Read-only by design** - the only command sent to Starlink is `Restart`; stow/unstow and configuration writes are deliberately not implemented.

## Features

- **Remote access** - monitor and control your dish from anywhere; no local Starlink Wi-Fi or router access is needed.
- **Auto-discovery** - every dish and router on the account is found automatically after you paste one cookie. New hardware is picked up on the next poll.
- **Telemetry** - throughput (down/up), ping latency, obstruction fraction, orientation (boresight azimuth, tilt), uptime, boot count, searching events and outage totals.
- **Remote restart** - a Restart button per dish and router. This is the only state-changing command the integration sends: stow/unstow and configuration writes were removed, everything else is read-only.
- **Event content** - the event platform fires typed events, and a **Last Event** sensor per device shows the latest event as readable text with its raw detail (cause, duration, alert name, before/after) as attributes.
- **Self-healing authentication** - the integration keeps the browser session alive and, when the short-lived access cookies expire but the SSO session is still valid, mints a bearer token through `auth/auth/refresh-token` (the same call the web app uses) and keeps polling without a re-authentication, detects a session that SpaceX has invalidated and raises a **repair issue** with a fix flow, so the new cookie can be entered right where the problem is reported.
- **Connection log while connecting** - every cookie is checked in stages and the dialog shows what happens as it happens: cookie parsed, portal session primed, account API answered, service lines and hardware discovered, integration reloaded - each line with its outcome and timing, and the verdict spelled out when something is refused.
- **Diagnostics** - one-click download (Settings > Devices & Services > Starlink Remote > Download diagnostics) with the cookie redacted.
- **Translated entities** - entity names come from the translation files, ready for other languages.

## Screenshots

| Dish sensors | Router sensors |
| :---: | :---: |
| <img src="docs/images/sensors-dish.png" alt="Sensors exposed for the Starlink dish" width="264"> | <img src="docs/images/sensors-router.png" alt="Sensors exposed for the Starlink router" width="265"> |

## Requirements

| Item | Requirement |
| --- | --- |
| Home Assistant | 2024.11 or newer |
| Account | An active Starlink consumer account (starlink.com, not the Enterprise portal) |
| Network | Outbound HTTPS to `api.starlink.com` and `www.starlink.com` |

## Installation

### Option 1: HACS (recommended)

1. Open **HACS** in your Home Assistant instance.
2. Click the three dots in the top right and select **Custom repositories**.
3. Add `https://github.com/clever-tour/ha-starlink-remote` with category `Integration`.
4. Click **Install**.
5. Restart Home Assistant.

### Option 2: Manual

1. Download the latest release.
2. Copy the `custom_components/starlink_remote` folder into your HA `config/custom_components/` directory.
3. Restart Home Assistant.

## Configuration

1. Go to **Settings > Devices & Services**.
2. Click **Add Integration** and search for **Starlink Remote**.
3. Paste your Starlink browser cookie (see below).

Only one entry per Starlink account is accepted: the account number inside the cookie is used as the unique id.

While the cookie is being checked, the dialog walks through the connection and
shows each step as it completes, so a failure tells you *where* it failed instead
of just "invalid auth":

```
### Starlink connection check

✅ Cookie parsed — 7 cookie pairs, account: 1234567 · `2 ms`
✅ Portal primed — /account/home → HTTP 200, session cookies: 4 · `310 ms`
✅ Account API answered — GET /api/webagg/v2/service-lines → HTTP 200, 1841 bytes · `180 ms`
✅ Service lines — 1 service line(s), 1 terminal(s), 1 router(s) · `0 ms`
✅ Hardware discovery — 2 device id(s): Router-A…, ut010203… · `0 ms`

**Verdict:** session is live - the account API answered with data.
```

A refused cookie ends on the same screen with the failing line marked and the
verdict spelled out (`the session is stale or was copied incompletely`), and the
same log appears for the **Configure** dialog and the repair fix flow - the latter
also re-checks that the integration reloaded and polled successfully before it
reports success.

### How to get your login cookie

1. Log in to [starlink.com/account/home](https://www.starlink.com/account/home).
2. Open the browser developer tools (`F12`) and go to the **Network** tab.
3. Reload the page.
4. Click any request to `www.starlink.com` and find the `cookie:` header in the **Request Headers** section.
5. Copy the **entire string** and paste it into the Home Assistant configuration flow.

> [!TIP]
> Use a browser other than your daily driver. Logging in to starlink.com again with the same browser rotates the session and invalidates the cookie you copied.

> [!TIP]
> If the cookie does get invalidated, you do not have to delete the integration: use the **Fix** button on the repair card (or the integration's **Configure** dialog) to paste a fresh one. Entity history is preserved either way.

## Entities

| Entity | Device | Category |
| --- | --- | --- |
| State, Uptime, Downlink/Uplink throughput, Ping latency, Obstruction fraction | Dish (and State/Uptime on the router) | - |
| Boresight azimuth, Tilt angle, Boot count, Searching events, Total outages | Dish | Diagnostic |
| WiFi clients | Router | Diagnostic |
| Data usage (total), WiFi client counts | Dish, Router | Diagnostic |
| Connected | Router | - |
| Restart | Dish, Router | - |
| Last Event | Dish, Router | Diagnostic |
| Power | Dish (15-minute average) and router (PoE, when it powers the dish) | - |
| Energy | Dish (accumulated from the power series) | Diagnostic |
| Events | Dish, Router | - |

Sensors are grouped under the dish and router devices that were discovered on the account, so they can be assigned to an area like any other device.

### Events

The **Events** entity fires on every difference the poll can see between two
updates and carries a `summary` attribute with the same text the **Last Event**
sensor shows, so dish and Wi-Fi history reaches the logbook and can drive
automations. It reports `rebooted` (the dish's boot count went up, or uptime
dropped), `state_changed`, `searching` and `obstructed` (the causes the dish
logs for its own outages), `outage` (any other cause), `alert` (a thermal,
hardware or account flag, from the dish's own alert map or the account
telemetry), `update_state_changed` (a software update transition - the router
reports its failures here) and `clients_changed` (Wi-Fi clients joining or
leaving). Each event carries its detail as attributes: the cause and duration
of an outage, the alert name, the from/to of a transition.

### What the API does and does not say

**State** reports what the API actually answers. The dish does not return a
`CONNECTED`/`SEARCHING` enum on the current API version: it returns a
disablement code, which is reported verbatim when it is not `OKAY` (`BOOTING`,
`STOWED`, `THERMAL_SHUTDOWN`, ...) and `CONNECTED` otherwise. The router's own
state field is likewise unset, so its **State** reflects the device answering.

**Uptime** is shown in hours, with the raw value in seconds kept as an
attribute. It carries no duration device class on purpose: Home Assistant
converts a duration into the unit system's unit, which is seconds in a metric
setup, so the reading would be shown in seconds whatever unit were declared.

## Troubleshooting

**A repair card says the session expired.** SpaceX invalidated the cookie (usually because the account was signed in again somewhere else). Click **Fix** and paste a fresh cookie.

**Entities show `unknown` for a while.** The account is polled on an interval (default 60 s); `unknown` on the first cycle is normal. A value that stays `unknown` forever is usually a metric the current firmware does not report - see below.

**"Data Usage (Total)"** is read from the account's own data-usage aggregate: the total consumed in the **current billing cycle**, in GB, refreshed with the poll interval. Its attributes carry the cycle window, the plan bucket and the per-day breakdown, so it can be charted day by day. The figure is account data, not something the dish reports, and it is summed over every service line of the account.

**"Energy"** is the integral of the dish's power series: each poll integrates only the elapsed seconds since the previous one (so a minute is never counted twice), persists the total in the entry's storage file and keeps `state_class: total_increasing`, which lets Home Assistant build daily/monthly statistics from it. It starts at 0 when the series is first seen.

**"Power"** is read from two places, whichever the hardware reports. A dish that logs a power series in its history (newer firmware, one sample per second) gets the average of the last 15 minutes - the same figure the app's Power tile shows - with `samples`, `window_minutes`, `min_w` and `max_w` as attributes. A router that powers the dish over PoE gets `poe_stats.poe_power`. Bypassed routers and dishes without the series produce no power entity at all, so nothing sits at `unknown`.

**"WiFi Clients"** is the router's client count from the account telemetry snapshot, with the per-band counts (2.4 GHz / 5 GHz / ethernet) and the WAN byte counters as attributes. A router that is in bypass mode reports zero clients and `wifi_bypassed: true` - that is a real reading, not a missing one. The per-device gRPC surface (`api_version 129`) returns no client list at all.

Both entities report `unknown` only while a poll has not completed yet.

**Debug logging.** Add the following to `configuration.yaml` to capture a full poll cycle before opening an issue:

```yaml
logger:
  logs:
    custom_components.starlink_remote: debug
```

## Credits

Special thanks to **Eitol** for the excellent work on the [starlink-client](https://pypi.org/project/starlink-client/) library, which provided the foundational code examples and gRPC logic used to build this integration.

The generated protobuf modules under `custom_components/starlink_remote/spacex/` come from that project and carry its MIT notice in [`spacex/LICENSE`](custom_components/starlink_remote/spacex/LICENSE) (Copyright (c) 2024 Hector Oliveros).

## Support

For help, bug reports or feature requests:

- **GitHub Issues**: [open an issue](https://github.com/clever-tour/ha-starlink-remote/issues)
- **Signal Group**: [join our community](https://signal.group/#CjQKIGdi3Eu4cjebMN6Lmno_8BikvfyduehDNeBGTXjvHt7SEhD9VRQGqufkCsp8Khz7xKzT)

## License

This integration is released under the [MIT License](LICENSE).

# Development

Everything needed to work on the integration without a Starlink account, and to
see exactly what will be published before anything is pushed.

## Layout

| Path | What it is | Uploaded? |
| --- | --- | --- |
| `custom_components/starlink_remote/` | the integration | yes |
| `docs/images/` | screenshots referenced by the README | yes |
| `README.md`, `LICENSE`, `hacs.json`, `.gitignore` | repository metadata | yes |
| `.github/workflows/hacs.yml`, `hassfest.yml` | the GitHub validation actions | yes |
| `.github/workflows/tests.yml` | development CI (needs `tests/`) | no |
| `tests/` | 86 tests against the mock cloud | no |
| `devtools/starlink_mock/` | deterministic Starlink cloud | no |
| `devtools/validation/` | offline hassfest/HACS rules, credential scanner | no |
| `scripts/` | upload builder, validation runner, secret gate | no |
| `MEMORY/` | handover notes for the next maintainer | no |
| `release/` | generated: the exact upload set | no |
| `pyproject.toml`, `uv.lock`, `Makefile`, `docker-compose.dev.yml` | tooling | no |

## Setup

```bash
export PATH="$HOME/.local/bin:$PATH"
make install     # uv sync, Python 3.14, HA 2026.10.x
make test
```

Home Assistant 2026.x requires Python >= 3.14. An older interpreter makes `uv`
resolve a years-old Home Assistant without failing - check
`uv pip list | grep homeassistant` if anything looks ancient.

## The mock cloud

`devtools/starlink_mock` answers the portal page, the account JSON APIs and the
device gRPC-Web endpoint with protobuf messages built from the integration's own
`*_pb2` modules. The tests route `httpx` into it; `make mock` serves it over
HTTP for a live Home Assistant:

```bash
make mock &
export STARLINK_REMOTE_DEV_BASE_URL=http://127.0.0.1:8787
```

Scenarios: `healthy`, `expired`, `no_service_lines`, `server_error`,
`disabled`, `bypassed_router`, `zero_usage_total`, `degraded`. Switch at runtime
with `POST /__scenario`, nudge a value with `POST /__mutate`
(`{"dish": {"bootcount": 9}}`), inspect traffic with `GET /__requests`.

`docker compose -f docker-compose.dev.yml up` runs the real Home Assistant
against the same mock on port 8123.

## Power sensor

Two sources, both capability-gated:

- **Dish:** newer firmware appends a per-second power series to `GetHistory`
  (900 float32 values = the 15-minute window the app averages). The schema
  shipped here predates that field, so the array is recognised by shape (an
  unknown length-delimited field with 600-1200 plausible watt values) and
  averaged; `samples`, `window_minutes`, `min_w`, `max_w` are attributes.
  Verified live: 18.2 W average over 900 samples, matching the app's "18 W,
  average, last 15 minutes".
- **Router:** `poe_stats.poe_power` when the router powers the dish over PoE.

No entity is created when neither source reports, so there is no permanent
`unknown`.

**Energy** accumulates `average_w × elapsed_s / 3600` per poll, capped at the
series window (900 s) so a long gap cannot be invented; the total is persisted
next to the hardware history and exposed as `total_increasing` kWh. Mock coverage: the dish history carries the series (`power_samples`),
and the `router_power` scenario adds PoE stats.

## Session handling

The browser cookie carries short-lived access tokens and a longer-lived SSO
session. When the access token is rejected (`401 token_expired`) the coordinator
mints a bearer token with `GET starlink.com/api/auth/auth/refresh-token` and
retries the request with `Authorization: Bearer …`; the REST account APIs and
the gRPC-Web device endpoint both accept it. The cookie in the config entry stays
the source of truth, so nothing has to be re-pasted when only the access token
aged out. The connection log in the dialogs does the same refresh, which is why a
valid SSO cookie shows a live session even after the access token expired.

Mock scenario `expired_access_cookie` reproduces it (cookie 401s, minted bearer
succeeds) and is covered by both the coordinator and flow tests.

## HACS review constraints

Three points raise in review are now enforced by tests:

- **No blocking SSL work on the event loop.** `CookieProbe` builds its
  `httpx.Client` lazily (`probe.client`) inside the executor, and both the probe
  and the coordinator pass Home Assistant's preloaded
  `homeassistant.util.ssl.get_default_context()` as `verify=`, so no CA bundle is
  read while a flow step runs.
- **Diagnostics carry no personal data.** `entry.title` (account tail),
  `discovered_ids`, the device keys and `device_info["id"]` are redacted with
  `async_redact_data` / numbered keys; the cookie was already redacted. The
  regression test asserts the redaction, not just the absence of the cookie.
- **Upstream MIT notice.** `spacex/LICENSE` holds the starlink-client notice
  (Copyright (c) 2024 Hector Oliveros) and ships inside the integration folder;
  the README links to it.

## Upload set

`make upload` copies exactly this, and nothing else:

- `custom_components/starlink_remote/` (code, `manifest.json`, `strings.json`,
  `translations/en.json`, `brand/`, `spacex/` with its MIT notice)
- `README.md`, `LICENSE`, `hacs.json`
- `.github/workflows/hacs.yml`, `.github/workflows/hassfest.yml` (the GitHub actions)
- `docs/images/` (the screenshots the README renders)
- `.gitignore` (keeps a local `cookie.txt` out of the repository)

Deliberately excluded: test CI (`tests.yml`), `tests/`, `devtools/`, `MEMORY/`, release
tooling, `pyproject.toml`, the cookie example and the duplicate root icons.
HACS needs none of them, and a smaller repository is easier to review.

## Feature contract

`FEATURES.md` is the researched feature list: every sensor, binary sensor,
button, event type, flow step, storage file and mock scenario, with units,
device classes and categories. It is generated from the integration's own
entity descriptions, so it cannot disagree with the code.

```bash
make features        # regenerate FEATURES.md + devtools/features/snapshot.json
make features-check  # fail when a feature appeared, vanished or changed shape
make live-features   # compare a running instance against the contract
```

`features-check` runs in `make publish-check` and in CI, so an iteration that
drops or re-shapes a feature fails before anything is uploaded. The same
snapshot drives `tests/test_feature_contract.py`, which also asserts that
Home Assistant creates exactly the contracted entities, that buttons send
their documented protobuf request, and that no data-bearing scenario exposes a
subset of the entity set.

`make live-features` is informational until the test instance has an entry;
with `--strict` it fails on missing entities, unexpected entities or
`unknown`/`unavailable` sensor states - the check to run once the cookie is in
place. Button and event entities have no state until pressed or fired, which is
Home Assistant semantics, not a defect.

## What is verified

```bash
make test        # flows, coordinator, entities, events, storage, diagnostics, package, hygiene
make lint
make cov
```

The suite covers the three dialogs end to end (including the connection log),
session expiry + repair issue, multi-account entries, cookie persistence and
permissions, the legacy storage migration, the upload package and the repository
invariants.

## Before uploading: see the package

```bash
make upload      # rebuilds release/ from a whitelist
ls release       # exactly what gets published
```

`release/` contains only the binding. The builder copies an explicit list of
paths (`scripts/build-upload.sh`), so a new development file can never ride
along; `scripts/verify-package.sh` asserts the result (no `tests/`, `devtools/`,
`MEMORY/`, venv, bytecode, `cookie.txt`).

## Validation without publishing

Every push to a public repository runs hassfest and the HACS action; a failing
run is visible and, with a tag, creates a public version. Both can be run
locally against `release/`:

```bash
make validate          # offline: the same rules, no network, no push
make validate-docker   # the official images the actions use
```

`make validate` runs `devtools/validation/validate_repo.py`, which implements
the hassfest manifest/translation rules and the HACS repository rules for a
custom integration, plus the credential scan. It is fast enough for a pre-commit
hook and is what `make publish-check` gates on.

`make validate-docker` runs exactly what GitHub runs:

```bash
docker run --rm -v "$PWD/release":/github/workspace ghcr.io/home-assistant/hassfest
docker run --rm -e INPUT_CATEGORY=integration -e INPUT_GITHUB_TOKEN=$GITHUB_TOKEN \
  -v "$PWD/release":/github/workspace ghcr.io/hacs/action:main
```

Nothing is pushed and no tag is created, so a failure stays local. The HACS
image asks the GitHub API about the repository (description, topics, releases),
so it needs a token; the offline rules cover everything that does not.

## Live testing

The test instance is a private Home Assistant (2026.3.4, Europe/Amsterdam); its
address comes from `HA_URL`, default `http://homeassistant.local:8123`. Its long-lived token is stored in the key vault as `${NW_KEY_NAME}`;
it is never copied into this repository, never written to a file and never
printed.

```bash
make live-check        # auth + instance + Starlink entries
make live-states       # the integration's entities and values
make live-diagnostics  # download diagnostics, prove the cookie is redacted
make live-reload       # reload the entry after an update
make live-cookie       # push the the key vault cookie through the config flow
make live-test         # the tests marked `live`, against the instance
```

`scripts/live.sh` does the token handling: it reads `${NW_KEY_NAME}` from the key vault
into the process environment (`NWKEYS_INSECURE=1` is required because the
gateway re-signs TLS), then runs `python -m devtools.live`. Override the entry
name with `NW_KEY_NAME`, the instance with `HA_URL`; nothing is cached.

The Starlink cookie is not in the repository either. When it is provided it
lives in the key vault as `starlink_cookie` (override with `STARLINK_COOKIE_KEY`),
and `make live-cookie` pushes it into the config flow over the API - the value
exists only in the vault and in the HA instance's own encrypted storage. For a
local run against the mock cloud, point `STARLINK_REMOTE_COOKIE_FILE` at a file
outside the tree:

```bash
export STARLINK_REMOTE_COOKIE_FILE="$HOME/.config/starlink-remote-dev/cookie.txt"
```

`make test` never touches the network: the live tests are skipped unless
`HA_URL` and `HA_TOKEN` are set. Note that the test instance runs the *released*
version of the binding, so fixes in this tree only appear there after an upload
and install.

## Credentials

The integration stores a starlink.com browser cookie. The rules that keep it out
of the upload:

- `cookie.txt`, `account_home.html`, `.storage/`, `*.har`, `.env*` are
  git-ignored, in the repository and in the component directory.
- `cookie.txt.example` carries placeholders only (`example`/`REDACTED`).
- `diagnostics.py` redacts the cookie even for the owner - diagnostics get
  pasted into public issues.
- `make secrets` scans the working tree, `release/` and **the whole git
  history** (gitleaks when installed, a built-in scanner otherwise), with rules
  for `Starlink.Com.Sso`/`Access.*`, GitHub and AWS tokens and private keys.
  Fake credentials are only tolerated in `devtools/starlink_mock/` and `tests/`.
- `make hooks` installs a pre-push hook that runs `make publish-check`.

If a cookie ever lands in a commit: rotate it on starlink.com first, then
rewrite history. Deleting the file is not enough - the blob stays reachable.

## HACS compliance

`make validate` enforces what the HACS default store and hassfest check:

- `manifest.json` has the required keys, a valid `iot_class`, pinned
  requirements, `codeowners` as `@handles` and a `version` matching
  `pyproject.toml`.
- `hacs.json` contains only schema keys.
- `strings.json` and `translations/en.json` have the same tree and the same
  placeholders.
- `brand/icon.png` and `brand/logo.png` exist.
- No `__pycache__`, `*.pyc`, `cookie.txt` or saved pages in the package.

A release is: bump `manifest.json` **and** `pyproject.toml`, commit, tag the same
version, `make upload`, upload `release/`.

## Troubleshooting

- **Tests fail with `Lingering timer ... Store._async_schedule_callback_delayed_write`**:
  the autouse `flush_storage_timers` fixture fires the delayed config-entry
  write; keep it if you add tests that reload entries.
- **A flow test returns the initial form with `errors=None`**: use
  `advance_flow()` from `tests/conftest.py`; calling `async_configure()` again
  re-enters the step and drops the error it was carrying.
- **Options flow raises `UnknownFlow`**: it lives in
  `hass.config_entries.options`, not in `hass.config_entries.flow`.
- **`uv` resolves Home Assistant 2021.x**: the venv interpreter is too old.

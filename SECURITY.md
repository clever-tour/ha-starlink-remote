# Security

## Credential in use

The integration authenticates with the browser cookie of a starlink.com
session. That cookie is a live credential: it grants access to the account until
SpaceX invalidates the session.

Where it is kept:

- in the config entry (`data["cookie"]`), managed by Home Assistant;
- mirrored to `<config>/.storage/starlink-remote-cookie-storage/<entry_id>/cookie.txt`
  with mode `0600`, deleted when the entry is removed;
- never in this repository. `cookie.txt` is git-ignored in the component
  directory, `cookie.txt.example` holds placeholders only.

Diagnostics redact the cookie even though the download is handed to the owner,
because diagnostics are routinely pasted into public issues.

## Test credentials

The live test instance's token (`${NW_KEY_NAME}`) and the Starlink test cookie
(`starlink_cookie`) live in the key vault. `scripts/live.sh` resolves them into a
process environment at run time; nothing is written to disk, echoed, or
committed. The repository contains only fake values (`*_mock`, `example*`) in
`devtools/` and `tests/`, which the secret scan tolerates for those paths only.

## Before publishing

`make secrets` must pass. It scans the tree, the upload package and every blob
in the git history for the Starlink session cookies and for GitHub/AWS tokens and
private keys. `make publish-check` runs it together with the tests and the HACS
validation; `make hooks` installs it as a pre-push hook.

If a credential is ever committed: rotate it first (log in again on
starlink.com, which invalidates the old session), then rewrite history. Deleting
the file does not remove the blob.

## Reporting

Open an issue for anything that is not a credential leak. Do not paste a cookie,
a HAR export or an unredacted diagnostics file into an issue.

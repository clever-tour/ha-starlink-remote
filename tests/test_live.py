"""Live checks against the real test instance.

The checks go through ``scripts/live.sh`` in a subprocess: that is the path a
maintainer actually uses, it resolves the token from the key vault itself, and the
harness-wide socket block of the HA pytest plugin does not apply to a child
process. Skipped unless ``HA_URL`` and ``HA_TOKEN`` are set, so ``make test``
never touches the network.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not (os.environ.get("HA_TOKEN") and os.environ.get("HA_URL")),
        reason="live instance not configured (HA_URL/HA_TOKEN)",
    ),
]

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "starlink_remote"


def run_live(*args: str, timeout: int = 90) -> subprocess.CompletedProcess[str]:
    """Run the live wrapper the way a maintainer would."""
    env = dict(os.environ)
    env.pop("STARLINK_COOKIE", None)
    return subprocess.run(
        [str(ROOT / "scripts/live.sh"), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def test_token_authenticates() -> None:
    """The token from the key vault opens the instance."""
    result = run_live("status")
    assert result.returncode == 0, result.stderr
    assert "auth          :" in result.stdout
    assert "instance      :" in result.stdout
    assert "entries       :" in result.stdout


def test_entities_are_readable() -> None:
    """Once an entry exists, its entities are readable and not unavailable."""
    status = run_live("status")
    if "entries       : 0" in status.stdout:
        pytest.skip("no starlink_remote entry on the test instance yet")

    result = run_live("states")
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) >= 10
    assert "unavailable" not in result.stdout


def test_diagnostics_do_not_leak_the_cookie() -> None:
    """Diagnostics download and carry no session material."""
    status = run_live("status")
    if "entries       : 0" in status.stdout:
        pytest.skip("no starlink_remote entry on the test instance yet")

    result = run_live("diagnostics")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cookie redacted: yes" in result.stdout
    assert "LEAK" not in result.stdout

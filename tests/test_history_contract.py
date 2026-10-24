"""Entity history must survive an update.

Home Assistant keeps history per entity *unique id*. Renaming a description key,
changing the unique-id format or dropping a platform orphans the old entity and
starts a new one with empty history. This test pins both against the released
version (origin/main) and allows only the removals that were asked for.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = "custom_components/starlink_remote"

#: Entity keys that were deliberately removed. Their entities disappear; every
#: other released key must keep existing with the same unique id.
REMOVED_KEYS = {"stow", "unstow"}

#: Added keys are new entities and start their history now.
ADDED_KEYS = {"last_event", "power", "energy"}


def released_source(name: str) -> str:
    """Return a file as it is in the released branch (origin/main)."""
    return subprocess.run(
        ["git", "-C", str(ROOT), "show", f"origin/main:{COMPONENT}/{name}"],
        capture_output=True, text=True, check=True,
    ).stdout


def keys_in(source: str) -> set[str]:
    """Return the description keys defined in a platform module."""
    return set(re.findall(r"key=[\"']([a-z0-9_]+)[\"']", source))


def current_keys(name: str) -> set[str]:
    return keys_in((ROOT / COMPONENT / name).read_text(encoding="utf-8"))


def test_unique_id_format_is_unchanged() -> None:
    """History is keyed on the unique id: the format must not drift."""
    base = (ROOT / COMPONENT / "entity_base.py").read_text(encoding="utf-8")
    assert 'f"{entry_id}_{target_id}_{description.key}"' in base


def test_released_entity_keys_are_kept() -> None:
    """Every released key still exists, except the two removals."""
    for module in ("sensor.py", "binary_sensor.py", "button.py", "event.py"):
        before = keys_in(released_source(module))
        after = current_keys(module)
        missing = before - after - REMOVED_KEYS
        assert not missing, f"{module}: keys lost (history would restart): {missing}"


def test_only_known_keys_were_added() -> None:
    """Additions are fine, but they must be the documented ones."""
    added: set[str] = set()
    for module in ("sensor.py", "binary_sensor.py", "button.py", "event.py"):
        added |= current_keys(module) - keys_in(released_source(module))
    assert added <= ADDED_KEYS, f"unexpected new entity keys: {added - ADDED_KEYS}"

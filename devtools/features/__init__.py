"""Feature inventory for the Starlink Remote integration.

The inventory is derived from the integration's own entity descriptions, so it
cannot disagree with what the code creates. `snapshot.json` freezes the result:
a feature that disappears, appears or changes shape shows up as a diff instead
of slipping through an iteration.
"""
from .inventory import (
    collect,
    diff,
    flow_steps,
    has_changes,
    load_snapshot,
    write_snapshot,
)

__all__ = ["collect", "diff", "flow_steps", "has_changes", "load_snapshot", "write_snapshot"]

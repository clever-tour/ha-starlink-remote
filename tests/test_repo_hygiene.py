"""Repository invariants: HACS shape and credential hygiene.

These are the checks that must keep passing after any change, including the
ones that decide whether the repository may be re-uploaded at all.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from devtools.validation import scan_secrets, validate_repo

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/starlink_remote"


def test_no_local_credentials_are_tracked() -> None:
    """Ignoring a credential is not enough - it must never be committed."""
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()

    assert not [path for path in tracked if path.endswith("/cookie.txt") or path == "cookie.txt"]
    assert not [path for path in tracked if path.startswith((".venv/", "release/", "MEMORY/"))]
    assert "custom_components/starlink_remote/cookie.txt.example" in tracked


def test_gitignore_covers_every_credential_path() -> None:
    """The local files the integration writes must stay untracked by default."""
    text = (ROOT / ".gitignore").read_text()
    for pattern in ("cookie.txt", "account_home.html", ".storage", "*.har", ".env"):
        assert pattern in text, f".gitignore lost {pattern}"


def test_cookie_example_is_placeholder_only() -> None:
    """The example file is shipped, so it may only carry obvious placeholders."""
    example = COMPONENT / "cookie.txt.example"
    values = re.findall(
        r"Starlink\.Com\.(?:Sso|Access\.[^=\s;]+)=([^;\s]+)", example.read_text()
    )
    assert values
    assert all(value.lower().startswith(("example", "redacted")) for value in values)


def test_no_credentials_in_the_tree_or_the_history() -> None:
    """The full gate: working tree, upload package and every reachable blob."""
    findings, _ = scan_secrets.scan_tree(ROOT)
    assert findings == []
    assert scan_secrets.scan_history(ROOT) == []


def test_manifest_and_translations_are_consistent() -> None:
    """Run the hassfest rules against the repository's component directory."""
    report = validate_repo.Report()
    manifest = validate_repo.validate_manifest(report, COMPONENT)
    validate_repo.validate_translations(report, COMPONENT, manifest)
    assert report.errors == []


def test_manifest_version_matches_the_project_version() -> None:
    """One version, so a release cannot ship a stale manifest."""
    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    project = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{manifest["version"]}"' in project


def test_hacs_json_is_schema_clean() -> None:
    """HACS rejects unknown keys in hacs.json."""
    hacs = json.loads((ROOT / "hacs.json").read_text())
    assert hacs["name"]
    assert not set(hacs) - validate_repo.HACS_JSON_KEYS


def test_declared_requirements_are_installed() -> None:
    """The test environment mirrors the manifest, so imports cannot fail in CI."""
    import google.protobuf
    import h2  # noqa: F401

    manifest = json.loads((COMPONENT / "manifest.json").read_text())
    assert any("protobuf" in requirement for requirement in manifest["requirements"])
    assert google.protobuf.__version__


def test_component_ships_no_bytecode_or_saved_pages() -> None:
    """Bytecode and scraped pages are never part of the binding."""
    for path in COMPONENT.rglob("*"):
        assert path.suffix != ".pyc"
        assert path.name not in {"__pycache__", "account_home.html", "cookie.txt"}

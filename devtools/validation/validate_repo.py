#!/usr/bin/env python3
"""Offline re-implementation of the hassfest and HACS checks that gate this repo.

The authoritative validators are the official images
(``ghcr.io/home-assistant/hassfest`` and ``ghcr.io/hacs/action:main``); this
script mirrors the rules that apply to a custom integration so the same
failures surface without a push, a tag or a public CI run. ``scripts/validate.sh
--docker`` runs the real images against the same directory.

Usage: python3 devtools/validation/validate_repo.py [package-dir]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

# --- rules taken from hassfest/manifest.py and the HACS action --------------
REQUIRED_MANIFEST_KEYS = ("domain", "name", "codeowners", "documentation", "issue_tracker", "version")
SUPPORTED_IOT_CLASSES = {
    "assumed_state",
    "calculated",
    "cloud_polling",
    "cloud_push",
    "local_polling",
    "local_push",
}
HACS_JSON_KEYS = {
    "name",
    "content_in_root",
    "zip_release",
    "filename",
    "hide_default_branch",
    "country",
    "homeassistant",
    "persistent_directory",
    "render_readme",
    "domains",
    "iot_class",
}
FORBIDDEN_NAMES = {"__pycache__", ".DS_Store", "cookie.txt", "account_home.html"}
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+([a-zA-Z0-9.\-+]*)$")


class Report:
    """Collect checks and print them in a stable, greppable format."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def check(self, condition: bool, message: str) -> bool:
        if not condition:
            self.errors.append(message)
        print(f"{'PASS' if condition else 'FAIL'}  {message}")
        return condition

    def warn(self, condition: bool, message: str) -> None:
        if not condition:
            self.warnings.append(message)
            print(f"WARN  {message}")


def _load_json(report: Report, path: Path, label: str) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.check(False, f"{label}: missing {path}")
        return {}
    except ValueError as err:
        report.check(False, f"{label}: invalid JSON ({err})")
        return {}
    report.check(isinstance(payload, dict), f"{label}: JSON object")
    return payload if isinstance(payload, dict) else {}


def validate_manifest(report: Report, component: Path) -> dict:
    """Check manifest.json the way hassfest does for a custom integration."""
    manifest = _load_json(report, component / "manifest.json", "manifest")
    if not manifest:
        return manifest

    for key in REQUIRED_MANIFEST_KEYS:
        report.check(key in manifest, f"manifest: required key '{key}'")
    keys = list(manifest)
    expected = ["domain", "name", *sorted(k for k in keys if k not in ("domain", "name"))]
    report.check(
        keys == expected,
        f"manifest: keys are domain, name, then alphabetical (got {', '.join(keys)})",
    )
    report.check(
        manifest.get("domain") == component.name,
        f"manifest: domain matches folder ({manifest.get('domain')!r} vs {component.name!r})",
    )
    report.check(
        bool(re.match(r"^[a-z0-9_]+$", str(manifest.get("domain", "")))),
        "manifest: domain is lowercase ascii with underscores",
    )
    report.check(bool(VERSION_RE.match(str(manifest.get("version", "")))), "manifest: valid version")
    report.check(
        isinstance(manifest.get("codeowners"), list)
        and all(str(owner).startswith("@") for owner in manifest.get("codeowners", [])),
        "manifest: codeowners are @handles",
    )
    for key in ("documentation", "issue_tracker"):
        report.check(
            str(manifest.get(key, "")).startswith("https://"),
            f"manifest: {key} is an https URL",
        )
    report.check(
        manifest.get("iot_class") in SUPPORTED_IOT_CLASSES,
        f"manifest: iot_class is supported ({manifest.get('iot_class')!r})",
    )
    report.check(
        isinstance(manifest.get("requirements"), list),
        "manifest: requirements is a list",
    )
    for requirement in manifest.get("requirements") or []:
        report.check(
            bool(re.search(r"[<>=~!]", str(requirement))),
            f"manifest: requirement pinned ({requirement})",
        )
    report.check(
        isinstance(manifest.get("dependencies", []), list),
        "manifest: dependencies is a list",
    )
    report.check(
        isinstance(manifest.get("config_flow"), bool),
        "manifest: config_flow is a boolean",
    )
    return manifest


def validate_translations(report: Report, component: Path, manifest: dict) -> None:
    """strings.json and translations/en.json must describe the same tree."""
    strings = _load_json(report, component / "strings.json", "strings")
    english = _load_json(report, component / "translations/en.json", "translations/en")
    if not strings or not english:
        return

    def flatten(node: object, prefix: str = "") -> dict[str, str]:
        flat: dict[str, str] = {}
        if isinstance(node, dict):
            for key, value in node.items():
                flat.update(flatten(value, f"{prefix}.{key}" if prefix else str(key)))
        else:
            flat[prefix] = str(node)
        return flat

    left, right = flatten(strings), flatten(english)
    missing = sorted(set(left) - set(right))
    extra = sorted(set(right) - set(left))
    report.check(not missing, f"translations: en.json covers every strings.json key ({len(missing)} missing)")
    report.check(not extra, f"translations: en.json has no orphan keys ({len(extra)} extra)")
    for key in sorted(set(left) & set(right)):
        report.check(
            set(re.findall(r"\{(\w+)\}", left[key])) == set(re.findall(r"\{(\w+)\}", right[key])),
            f"translations: placeholders match for {key}",
        )

    if manifest.get("config_flow"):
        report.check("config" in strings, "strings: config flow section present")
        report.check(
            "user" in (strings.get("config", {}).get("step") or {}),
            "strings: config.step.user described",
        )


def validate_hacs_json(report: Report, root: Path) -> None:
    hacs = _load_json(report, root / "hacs.json", "hacs.json")
    report.check(bool(hacs.get("name")), "hacs.json: name present")
    unknown = sorted(set(hacs) - HACS_JSON_KEYS)
    report.check(not unknown, f"hacs.json: only schema keys ({', '.join(unknown) or 'ok'})")


def validate_repository(report: Report, root: Path) -> None:
    report.check((root / "README.md").stat().st_size > 500 if (root / "README.md").exists() else False,
                 "repository: README.md present")
    report.check((root / "LICENSE").exists(), "repository: LICENSE present")
    report.check((root / "custom_components").is_dir(), "repository: custom_components/ present")


def validate_component_files(report: Report, root: Path, component: Path) -> None:
    report.check((component / "__init__.py").exists(), "component: __init__.py present")
    if (component / "manifest.json").exists():
        manifest = json.loads((component / "manifest.json").read_text())
        if manifest.get("config_flow"):
            report.check((component / "config_flow.py").exists(), "component: config_flow.py present")

    brand = component / "brand"
    report.check(
        (brand / "icon.png").exists() or (component / "icon.png").exists(),
        "component: brand icon present",
    )
    report.check(
        (brand / "logo.png").exists() or (component / "logo.png").exists(),
        "component: brand logo present",
    )

    for path in root.rglob("*"):
        if path.name in FORBIDDEN_NAMES or path.suffix == ".pyc":
            report.check(False, f"package: forbidden file {path.relative_to(root)}")


def validate_example_cookie(report: Report, root: Path) -> None:
    example = root / "custom_components/starlink_remote/cookie.txt.example"
    if not example.exists():
        return
    text = example.read_text(encoding="utf-8")
    values = re.findall(r"Starlink\.Com\.(?:Sso|Access\.[^=\s;]+)=([^;\s]+)", text)
    report.check(
        all(value.lower().startswith(("example", "redacted", "your_")) or value.isupper() for value in values),
        "package: cookie example carries placeholders only",
    )


def main(argv: list[str]) -> int:
    root = Path(argv[1] if len(argv) > 1 else "release").resolve()
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2

    report = Report()
    components = sorted((root / "custom_components").glob("*/manifest.json")) if (root / "custom_components").is_dir() else []
    if not components:
        report.check(False, "package: one custom component found")
        return _finish(report)

    validate_repository(report, root)
    validate_hacs_json(report, root)
    for manifest_path in components:
        component = manifest_path.parent
        manifest = validate_manifest(report, component)
        validate_translations(report, component, manifest)
        validate_component_files(report, root, component)
    validate_example_cookie(report, root)
    return _finish(report)


def _finish(report: Report) -> int:
    print()
    for warning in report.warnings:
        print(f"WARN  {warning}")
    if report.errors:
        print(f"{len(report.errors)} error(s)")
        return 1
    print("all offline checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

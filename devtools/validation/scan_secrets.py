#!/usr/bin/env python3
"""Credential gate for the working tree, the upload package and git history.

Runs without gitleaks so the check exists on any clone: the rules cover the
Starlink session cookies this integration stores plus the usual token shapes.
Matches are printed redacted - a scanner must never become the leak.

Usage:
  python3 devtools/validation/scan_secrets.py --root .
  python3 devtools/validation/scan_secrets.py --root release
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

TEXT_SUFFIXES = {".py", ".json", ".md", ".yaml", ".yml", ".txt", ".sh", ".toml", ".cfg", ".ini", ".html"}
SKIP_DIRS = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}

#: Values that are clearly placeholders, never credentials.
PLACEHOLDER = re.compile(r"(?i)^(redacted|example[_-]?.*|your[_-]?.*|x{3,}|<.*>|\$\{.*\}|none|null|changeme|placeholder.*)$")

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("starlink-cookie", re.compile(r"(?i)starlink\.com\.(?:sso|access[^=;\s]*)\s*=\s*([^\s;'\"]{8,})")),
    ("github-token", re.compile(r"\b(ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b")),
    ("aws-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("homeassistant-token", re.compile(r"\beyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("generic-secret", re.compile(r"(?i)\b(?:api[_-]?key|password|passwd|secret|access[_-]?token)\s*[:=]\s*['\"]([A-Za-z0-9/+=_\-]{24,})['\"]")),
]

#: Files whose whole purpose is to show the shape of a credential.
EXAMPLE_FILES = {"cookie.txt.example"}

#: Paths where a fake credential is the point (the mock cloud and its tests).
#: Only the provider-cookie rule is relaxed there; token shapes stay enforced.
RULE_PATH_ALLOWLIST = {
    "starlink-cookie": ("devtools/starlink_mock", "tests"),
}

GITIGNORE_REQUIRED = ("cookie.txt", "account_home.html", ".storage", "*.har")


def redact(value: str) -> str:
    """Return a hint of the match, never the value."""
    return f"{value[:3]}…({len(value)} chars)"


def scan_text(path: Path, text: str, *, enforce_all: bool = True) -> list[str]:
    findings: list[str] = []
    for name, pattern in RULES:
        allowed = RULE_PATH_ALLOWLIST.get(name, ())
        if enforce_all and any(str(path).startswith(prefix) for prefix in allowed):
            continue
        for match in pattern.finditer(text):
            value = match.group(1) if match.groups() else match.group(0)
            if PLACEHOLDER.match(value):
                continue
            line = text.count("\n", 0, match.start()) + 1
            findings.append(f"{path}:{line}: {name} -> {redact(value)}")
    return findings


def scan_tree(root: Path) -> tuple[list[str], int]:
    findings: list[str] = []
    scanned = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned += 1
        hits = scan_text(path.relative_to(root), text)
        # An example file may only carry placeholders; anything else is a leak.
        if path.name in EXAMPLE_FILES:
            for hit in hits:
                findings.append(f"{hit} (example file must only hold placeholders)")
            continue
        findings.extend(hits)
    return findings, scanned


def scan_history(root: Path, limit: int = 400_000) -> list[str]:
    """Scan every blob reachable from any ref."""
    if not (root / ".git").exists():
        return []
    try:
        log = subprocess.run(
            ["git", "-C", str(root), "log", "--all", "-p", "--unified=0"],
            capture_output=True,
            text=True,
            errors="ignore",
            check=False,
        ).stdout
    except OSError:
        return []
    findings: list[str] = []
    current_path = ""
    for line in log[:limit].splitlines():
        if line.startswith("+++ b/"):
            current_path = line[6:]
            continue
        if not line.startswith(("+", "-")) or line.startswith(("+++", "---")):
            continue
        for name, pattern in RULES:
            allowed = RULE_PATH_ALLOWLIST.get(name, ())
            if any(current_path.startswith(prefix) for prefix in allowed):
                continue
            for match in pattern.finditer(line):
                value = match.group(1) if match.groups() else match.group(0)
                if PLACEHOLDER.match(value):
                    continue
                findings.append(f"history: {current_path}: {name} -> {redact(value)}")
    return sorted(set(findings))


def check_gitignore(root: Path) -> list[str]:
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        return [".gitignore is missing"]
    text = gitignore.read_text(encoding="utf-8")
    return [f".gitignore does not cover {pattern}" for pattern in GITIGNORE_REQUIRED if pattern not in text]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="tree to scan (default: .)")
    parser.add_argument("--skip-history", action="store_true", help="do not scan git history")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    findings, scanned = scan_tree(root)
    if not args.skip_history:
        findings.extend(scan_history(root))
    findings.extend(check_gitignore(root))

    print(f"scanned {scanned} text files under {root}")
    if findings:
        for finding in findings:
            print(f"LEAK  {finding}")
        print(f"{len(findings)} finding(s) - do not publish this tree")
        return 1
    print("no credentials found")
    return 0


if __name__ == "__main__":
    sys.exit(main())

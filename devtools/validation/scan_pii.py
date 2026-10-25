#!/usr/bin/env python3
"""Scan a tree for personal data that must not be published.

Patterns cover what this project can plausibly leak: account/service-line
numbers, terminal and router ids, e-mail addresses, private IPs, internal host
names and coordinate pairs. Matches are masked; the scanner never prints the
value it flags.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SKIP = {".git", ".venv", "__pycache__", "node_modules", "release", "MEMORY"}
TEXT = {".py", ".json", ".md", ".yaml", ".yml", ".txt", ".sh", ".toml", ".cfg", ".html", ".js"}

PATTERNS = {
    "account-number": re.compile(r"\bACC-[0-9]{6,}-[0-9]{4,}-[0-9]{2,}\b"),
    "service-line": re.compile(r"\bSL-[0-9]{6,}-[0-9]{4,}-[0-9]{2,}\b"),
    "terminal-id": re.compile(r"\but[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"),
    "router-id": re.compile(r"\bRouter-[0-9A-F]{12,24}\b"),
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "private-ip": re.compile(r"\b(?:10|192\.168|172\.(?:1[6-9]|2[0-9]|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    "internal-host": re.compile(r"\b(?!homeassistant\.local)[a-z0-9-]+\.(?:sol-automatic\.com|lan|local)\b"),
    "coordinates": re.compile(r"-?\d{1,3}\.\d{4,},\s*-?\d{1,3}\.\d{4,}"),
}


def redact(value: str) -> str:
    return f"{value[:4]}…({len(value)} chars)"


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(part in SKIP for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{path.relative_to(root)}:{line}: {name} -> {redact(match.group(0))}")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    findings = scan(root)
    if findings:
        for finding in findings:
            print(f"PII  {finding}")
        print(f"{len(findings)} finding(s)")
        return 1
    print("no personal data found")
    return 0


if __name__ == "__main__":
    sys.exit(main())

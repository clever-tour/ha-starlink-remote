"""The upload package: exactly the binding, nothing from the development tree."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from devtools.validation import validate_repo

ROOT = Path(__file__).resolve().parents[1]

#: Exactly what HACS, Home Assistant and the README need - nothing else.
EXPECTED_TOP_LEVEL = {
    ".github",
    ".gitignore",
    "LICENSE",
    "README.md",
    "custom_components",
    "docs",
    "hacs.json",
}


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the upload package once for this module."""
    destination = tmp_path_factory.mktemp("upload") / "release"
    subprocess.run(
        [str(ROOT / "scripts/build-upload.sh"), str(destination)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return destination


def test_package_holds_only_the_binding(package: Path) -> None:
    """Development material is excluded by construction, not by an ignore list."""
    top_level = {entry.name for entry in package.iterdir()}
    assert top_level == EXPECTED_TOP_LEVEL

    files = {path.relative_to(package).as_posix() for path in package.rglob("*") if path.is_file()}
    assert "custom_components/starlink_remote/manifest.json" in files
    assert "hacs.json" in files
    assert "docs/REFERENCE.md" in files
    for forbidden in ("tests", "devtools", "MEMORY", "release", ".venv", "pyproject.toml", "uv.lock"):
        assert not any(path.startswith(forbidden) or path == forbidden for path in files)


def test_package_has_no_bytecode_or_credentials(package: Path) -> None:
    """Nothing local, nothing compiled, no real cookie."""
    names = [path.name for path in package.rglob("*")]
    assert "__pycache__" not in names
    assert not [name for name in names if name.endswith(".pyc")]
    assert "cookie.txt" not in names
    # The example file is development-only and must not be published.
    assert "cookie.txt.example" not in names


def test_package_passes_the_offline_validators(package: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The same hassfest/HACS rules the CI runs, applied to the upload set."""
    assert validate_repo.main(["validate", str(package)]) == 0
    capsys.readouterr()


def test_package_and_manifest_versions_agree(package: Path) -> None:
    """A release tag has to match the manifest; keep pyproject in step too."""
    manifest = json.loads(
        (package / "custom_components/starlink_remote/manifest.json").read_text()
    )
    project = (ROOT / "pyproject.toml").read_text()
    assert f'version = "{manifest["version"]}"' in project


def test_verify_script_accepts_the_package(package: Path) -> None:
    """The guard the pre-commit hook runs agrees."""
    result = subprocess.run(
        [str(ROOT / "scripts/verify-package.sh"), str(package)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_github_validation_workflows_are_shipped(package: Path) -> None:
    """The HACS and hassfest actions must run on GitHub."""
    workflows = package / ".github/workflows"
    assert (workflows / "hacs.yml").is_file()
    assert (workflows / "hassfest.yml").is_file()
    # Development CI stays out of the published repository.
    assert not (workflows / "tests.yml").exists()


def test_upstream_notice_is_shipped(package: Path) -> None:
    """The generated protobuf code keeps the MIT notice it came with."""
    notice = package / "custom_components/starlink_remote/spacex/LICENSE"
    assert notice.is_file()
    text = notice.read_text()
    assert "Hector Oliveros" in text and "MIT License" in text

"""On-disk session state: permissions, purge policy and the legacy migration."""
from __future__ import annotations

import json
import os
import shutil
from typing import Any

import pytest

from custom_components.starlink_remote import storage
from custom_components.starlink_remote.const import STORAGE_DIR
from custom_components.starlink_remote.storage import HISTORY_FILE


@pytest.fixture(autouse=True)
def clean_storage(hass: Any) -> None:
    """Start each test from an empty storage directory (it lives in the HA test config)."""
    shutil.rmtree(storage.storage_dir(hass), ignore_errors=True)


def test_cookie_roundtrip_is_owner_only(hass: Any) -> None:
    """The cookie is written with 0600 and read back verbatim."""
    storage.save_cookie(hass, "entry1", "Starlink.Com.Sso=abc")
    path = storage.cookie_path(hass, "entry1")

    assert os.stat(path).st_mode & 0o777 == 0o600
    assert storage.load_cookie(hass, "entry1") == "Starlink.Com.Sso=abc"


def test_empty_cookie_removes_the_file(hass: Any) -> None:
    """Writing an empty credential would fake a session; it removes the file."""
    storage.save_cookie(hass, "entry1", "a=b")
    storage.save_cookie(hass, "entry1", "")
    assert not os.path.exists(storage.cookie_path(hass, "entry1"))
    assert storage.load_cookie(hass, "entry1") == ""


def test_discovered_ids_roundtrip(hass: Any) -> None:
    """The hardware history survives a restart."""
    storage.save_discovered_ids(hass, "entry1", {"ut1", "Router-2"})
    assert storage.load_discovered_ids(hass, "entry1") == {"ut1", "Router-2"}


def test_broken_history_is_ignored(hass: Any) -> None:
    """A corrupt metrics file must not break setup."""
    path = storage.history_path(hass, "entry1")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("{not json")

    assert storage.load_discovered_ids(hass, "entry1") == set()


def test_purge_removes_the_credential_and_keeps_the_metrics(hass: Any) -> None:
    """Removing the entry logs the account out but keeps the entity identity."""
    storage.save_cookie(hass, "entry1", "secret")
    storage.save_discovered_ids(hass, "entry1", {"ut1"})
    other = storage.entry_dir(hass, "entry2")
    os.makedirs(other, exist_ok=True)
    with open(os.path.join(other, "cookie.txt"), "w", encoding="utf-8") as handle:
        handle.write("other")

    removed = storage.purge_session_data(hass, "entry1")

    assert not os.path.exists(storage.cookie_path(hass, "entry1"))
    assert os.path.exists(storage.history_path(hass, "entry1"))
    assert len(removed) == 1
    # Another account's credential is untouched.
    assert os.path.exists(os.path.join(other, "cookie.txt"))


def test_migrate_legacy_files_claims_the_matching_account(hass: Any) -> None:
    """The flat pre-v3 layout is moved into the entry directory that owns it."""
    flat = storage.storage_dir(hass)
    os.makedirs(flat, exist_ok=True)
    with open(os.path.join(flat, "cookie.txt"), "w", encoding="utf-8") as handle:
        handle.write("starlink.com.account_number=1234567; Starlink.Com.Sso=x")
    with open(os.path.join(flat, HISTORY_FILE), "w", encoding="utf-8") as handle:
        json.dump({"discovered_ids": ["ut1"]}, handle)

    moved = storage.migrate_legacy_files(hass, "entry1", "1234567", sole_entry=True)

    assert len(moved) == 2
    assert storage.load_discovered_ids(hass, "entry1") == {"ut1"}
    assert "Starlink.Com.Sso" in storage.load_cookie(hass, "entry1")


def test_migrate_leaves_another_accounts_cookie_alone(hass: Any) -> None:
    """A cookie that names a different account is not claimed."""
    flat = storage.storage_dir(hass)
    os.makedirs(flat, exist_ok=True)
    with open(os.path.join(flat, "cookie.txt"), "w", encoding="utf-8") as handle:
        handle.write("starlink.com.account_number=9999999; Starlink.Com.Sso=x")

    assert storage.migrate_legacy_files(hass, "entry1", "1234567", sole_entry=False) == []
    assert os.path.exists(os.path.join(flat, "cookie.txt"))


def test_storage_dir_is_under_dot_storage(hass: Any) -> None:
    """Everything the integration keeps lives below <config>/.storage."""
    assert storage.storage_dir(hass).endswith(os.path.join(".storage", STORAGE_DIR))

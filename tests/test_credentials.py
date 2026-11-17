from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from pagerunner.errors import CredentialMissing, RunnerError
from pagerunner.session.credentials import CredentialStore


def test_set_get_roundtrip_and_encrypted_at_rest(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "state" / "credentials.enc")
    store.set("homeassistant", "admin", "s3cret-value")
    raw = store.store_path.read_bytes()
    assert b"s3cret-value" not in raw
    assert b"admin" not in raw
    cred = store.get("homeassistant")
    assert cred.username == "admin"
    assert cred.password == "s3cret-value"


def test_get_unknown_ref_raises_credential_missing(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "c.enc")
    with pytest.raises(CredentialMissing) as exc_info:
        store.get("nope")
    assert exc_info.value.taxonomy == "credential_missing"


def test_list_and_delete(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "c.enc")
    store.set("b_ref", "u", "p")
    store.set("a_ref", "u", "p")
    assert store.list_refs() == ["a_ref", "b_ref"]
    assert store.delete("a_ref") is True
    assert store.delete("a_ref") is False
    assert store.list_refs() == ["b_ref"]


def test_key_and_store_permissions(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "state" / "credentials.enc")
    store.set("x", "u", "p")
    assert stat.S_IMODE(os.stat(store.store_path.parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(store.key_path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(store.store_path).st_mode) == 0o600


def test_tampered_store_is_rejected(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "c.enc")
    store.set("x", "u", "p")
    data = bytearray(store.store_path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    store.store_path.write_bytes(bytes(data))
    with pytest.raises(RunnerError, match="decrypt"):
        store.get("x")

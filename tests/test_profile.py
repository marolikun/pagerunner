from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from pagerunner.errors import ProfileValueMissing
from pagerunner.session.profile import ProfileStore


def test_save_and_load_roundtrip(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"email": "a@example.invalid"})
    assert ProfileStore(tmp_path / "profile").load() == {"email": "a@example.invalid"}


def test_get_returns_value(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"name": "Erika Musterfrau"})
    assert store.get("name") == "Erika Musterfrau"


def test_get_unknown_ref_raises(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    with pytest.raises(ProfileValueMissing):
        store.get("does-not-exist")


def test_store_dir_and_file_are_private(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"name": "x"})
    dir_mode = stat.S_IMODE(os.stat(store.root).st_mode)
    file_mode = stat.S_IMODE(os.stat(store.root / "values.json").st_mode)
    assert dir_mode == 0o700
    assert file_mode == 0o600


def test_set_value_delete_list_refs(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.set_value("name", "Erika Musterfrau")
    store.set_value("phone", "+49 123 456")
    assert store.get("name") == "Erika Musterfrau"
    assert store.list_refs() == ["name", "phone"]
    assert store.delete("phone") is True
    assert store.delete("phone") is False
    assert store.list_refs() == ["name"]
    # permissions stay private after set/delete
    dir_mode = stat.S_IMODE(os.stat(store.root).st_mode)
    file_mode = stat.S_IMODE(os.stat(store.root / "values.json").st_mode)
    assert dir_mode == 0o700
    assert file_mode == 0o600

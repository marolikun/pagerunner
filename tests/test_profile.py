from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from pagerunner.errors import ProfileValueMissing
from pagerunner.inbound.validator import _FORBIDDEN_VALUE_REFS
from pagerunner.session.profile import STANDARD_VALUE_REFS, VALUE_REF_ALIASES, ProfileStore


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


def test_get_resolves_alias_to_canonical(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"first_name": "Erika"})
    assert store.get("vorname") == "Erika"


def test_get_alias_is_case_insensitive(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"zip": "12345"})
    assert store.get("PLZ") == "12345"


def test_get_exact_key_wins_over_alias(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"first_name": "Erika", "vorname": "Erik"})
    assert store.get("vorname") == "Erik"


def test_get_alias_without_canonical_still_raises(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"first_name": "Erika"})
    with pytest.raises(ProfileValueMissing):
        store.get("telefonnummer")


def test_aliases_only_target_standard_refs_and_never_credentials() -> None:
    assert set(VALUE_REF_ALIASES.values()) <= set(STANDARD_VALUE_REFS)
    assert not set(VALUE_REF_ALIASES) & {ref.lower() for ref in _FORBIDDEN_VALUE_REFS}


def test_example_profile_store_covers_all_standard_refs() -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "profile_store.example.json"
    data = json.loads(example.read_text(encoding="utf-8"))
    assert set(STANDARD_VALUE_REFS) <= set(data)
    assert all(isinstance(key, str) and isinstance(value, str) for key, value in data.items())

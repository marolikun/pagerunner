from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from pagerunner.__main__ import main
from pagerunner.errors import ProfileValueMissing, RunnerError
from pagerunner.models.job import Job
from pagerunner.session.profile import ProfileStore
from pagerunner.session.site_profiles import SiteProfileStore


@pytest.fixture
def site_store(tmp_path: Path) -> SiteProfileStore:
    return SiteProfileStore(tmp_path / "profile")


@pytest.fixture
def store(tmp_path: Path) -> ProfileStore:
    s = ProfileStore(tmp_path / "profile")
    s.save({"email": "a@example.invalid", "email_work": "work@example.invalid", "name": "Erika"})
    return s


# --- SiteProfileStore ---


def test_roundtrip_and_permissions(site_store: SiteProfileStore) -> None:
    site_store.set_mapping("arbeit", "firma.example", "email", "email_work")
    site_store.set_mapping("arbeit", "default", "name", "name")
    loaded = site_store.load()
    assert loaded == {
        "arbeit": {"default": {"name": "name"}, "firma.example": {"email": "email_work"}}
    }
    assert site_store.list_profiles() == ["arbeit"]
    assert os.stat(site_store.root).st_mode & 0o777 == 0o700
    assert os.stat(site_store._file).st_mode & 0o777 == 0o600


def test_malformed_file_raises(site_store: SiteProfileStore) -> None:
    site_store.ensure_private()
    site_store._file.write_text("[1,2]", encoding="utf-8")
    with pytest.raises(RunnerError, match="malformed"):
        site_store.load()


def test_delete_mapping_cleans_up_empty_host_and_profile(site_store: SiteProfileStore) -> None:
    site_store.set_mapping("p", "h.example", "email", "email_work")
    assert site_store.delete_mapping("p", "h.example", "email") is True
    assert site_store.load() == {}
    assert site_store.delete_mapping("p", "h.example", "email") is False


def test_resolve_longest_suffix_match_wins(site_store: SiteProfileStore) -> None:
    site_store.set_mapping("p", "rp-online.de", "email", "email_alias")
    site_store.set_mapping("p", "news.rp-online.de", "email", "email_news")
    site_store.set_mapping("p", "default", "email", "email")
    assert site_store.resolve("p", "news.rp-online.de", "email") == "email_news"
    assert site_store.resolve("p", "www.rp-online.de", "email") == "email_alias"
    assert site_store.resolve("p", "other.example", "email") == "email"  # default
    assert site_store.resolve("p", None, "email") == "email"  # default without host


def test_resolve_no_mapping_returns_logical_unchanged(site_store: SiteProfileStore) -> None:
    site_store.set_mapping("p", "default", "email", "email_work")
    assert site_store.resolve("p", "anything.example", "name") == "name"


def test_resolve_unknown_profile_raises_without_leak(site_store: SiteProfileStore) -> None:
    with pytest.raises(ProfileValueMissing, match="unknown site profile") as exc:
        site_store.resolve("gibtsnicht", "x.example", "email")
    assert exc.value.details == {"profile": "gibtsnicht"}


# --- ProfileStore.get_resolved ---


def test_get_resolved_without_profile_is_direct_lookup(store: ProfileStore) -> None:
    assert store.get_resolved("email") == "a@example.invalid"
    assert store.get_resolved("mail") == "a@example.invalid"  # alias still works


def test_get_resolved_with_profile_uses_mapping(
    store: ProfileStore, site_store: SiteProfileStore
) -> None:
    site_store.set_mapping("arbeit", "firma.example", "email", "email_work")
    site_store.set_mapping("arbeit", "default", "email", "email")
    assert (
        store.get_resolved(
            "email", profile="arbeit", host="firma.example", site_profiles=site_store
        )
        == "work@example.invalid"
    )
    assert (
        store.get_resolved(
            "email", profile="arbeit", host="other.example", site_profiles=site_store
        )
        == "a@example.invalid"
    )
    # field without mapping falls back to direct lookup
    assert (
        store.get_resolved("name", profile="arbeit", host="firma.example", site_profiles=site_store)
        == "Erika"
    )


def test_get_resolved_unknown_profile_raises(
    store: ProfileStore, site_store: SiteProfileStore
) -> None:
    with pytest.raises(ProfileValueMissing, match="unknown site profile"):
        store.get_resolved("email", profile="nope", host="x", site_profiles=site_store)


# --- job model ---


def test_job_profile_field_pattern() -> None:
    job = Job.model_validate(
        {
            "job_id": "j-1",
            "type": "form_submit",
            "url": "https://example.com",
            "fields": [{"selector": "#n", "value_ref": "name"}],
            "submit_selector": "#s",
            "success_text": "ok",
            "profile": "arbeit",
        }
    )
    assert job.profile == "arbeit"
    with pytest.raises(ValidationError):
        Job.model_validate(
            {
                "job_id": "j-1",
                "type": "form_submit",
                "url": "https://example.com",
                "fields": [{"selector": "#n", "value_ref": "name"}],
                "submit_selector": "#s",
                "success_text": "ok",
                "profile": "bad profile!",
            }
        )


def test_contract_json_contains_profile() -> None:
    disk = json.loads(
        (Path(__file__).resolve().parents[1] / "docs" / "contracts" / "job.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert "profile" in disk["properties"]
    assert Job.model_json_schema() == disk


# --- CLI ---


def test_siteprofile_cli_set_list_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(tmp_path / "profile"))
    assert main(["siteprofile", "set", "arbeit", "default", "email", "email_work"]) == 0
    assert main(["siteprofile", "set", "arbeit", "firma.example", "email", "email_firma"]) == 0
    assert main(["siteprofile", "list"]) == 0
    out = capsys.readouterr().out
    assert "arbeit default email -> email_work" in out
    assert "arbeit firma.example email -> email_firma" in out
    # mapping file is private
    assert os.stat(tmp_path / "profile" / "site_profiles.json").st_mode & 0o777 == 0o600
    assert main(["siteprofile", "delete", "arbeit", "default", "email"]) == 0
    capsys.readouterr()  # discard the delete confirmation
    assert main(["siteprofile", "list"]) == 0
    out = capsys.readouterr().out
    assert "default" not in out and "firma.example" in out
    assert main(["siteprofile", "delete", "arbeit", "default", "email"]) == 1

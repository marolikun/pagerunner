"""B-46: credential/value_ref domain scoping (allowed_hosts per vault entry).

Key-Vault-style: a vault entry may pin the hosts it may be used for; a job (or a step's own
goto URL) targeting another host is rejected with taxonomy `ref_host_not_allowed` before any
browser starts. Names only — values are never touched by the check.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import Settings
from pagerunner.errors import RefHostNotAllowed
from pagerunner.inbound.validator import enforce_ref_host_scoping, validate_job
from pagerunner.models.job import Job
from pagerunner.runner import run_job
from pagerunner.session.credentials import CredentialStore
from pagerunner.session.profile import ProfileStore
from pagerunner.session.site_profiles import SiteProfileStore


def _form_job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "scope-0001",
        "type": "form_submit",
        "url": "http://127.0.0.1:1/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "ok",
        "timeout_s": 10,
    }
    raw.update(overrides)
    return raw


def _browse_job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "scope-br-0001",
        "type": "browse",
        "url": "http://127.0.0.1:1/news.html",
        "steps": [{"action": "wait_for_selector", "selector": "#x"}],
        "timeout_s": 10,
    }
    raw.update(overrides)
    return raw


# --- store level ---


def test_credential_allowed_hosts_roundtrip_and_default(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "c.enc")
    store.set("router", "u", "p")
    assert store.allowed_hosts("router") == ["*"]  # new entry: unscoped (backwards compat)
    store.set("router", "u2", "p2", allowed_hosts=["192.168.0.1", "fritz.box"])
    assert store.allowed_hosts("router") == ["192.168.0.1", "fritz.box"]
    assert store.get("router").username == "u2"  # value still intact
    store.set_allowed_hosts("router", ["10.0.0.5"])
    assert store.allowed_hosts("router") == ["10.0.0.5"]
    assert store.allowed_hosts("unknown") is None
    assert store.list_entries() == {"router": ["10.0.0.5"]}
    # re-set without --allow-host keeps the scope
    store.set("router", "u3", "p3")
    assert store.allowed_hosts("router") == ["10.0.0.5"]


def test_credential_legacy_entry_without_hosts_is_unscoped(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "c.enc")
    store.set("legacy", "u", "p")
    data = store._load()
    del data["legacy"]["allowed_hosts"]  # simulate pre-B-46 store
    store._save(data)
    assert store.allowed_hosts("legacy") == ["*"]


def test_profile_store_legacy_strings_and_host_scoping(tmp_path: Path) -> None:
    store = ProfileStore(tmp_path / "profile")
    store.save({"email": "a@example.invalid", "name": " Erika "})  # legacy plain strings
    assert store.get("email") == "a@example.invalid"
    assert store.allowed_hosts("email") == ["*"]
    store.set_value("email_work", "b@work.invalid", allowed_hosts=["work.example"])
    assert store.get("email_work") == "b@work.invalid"
    assert store.allowed_hosts("email_work") == ["work.example"]
    assert store.allowed_hosts("mail") == ["*"]  # alias of email -> legacy entry
    assert store.allowed_hosts("nope") is None
    # re-set without allowed_hosts keeps scope
    store.set_value("email_work", "c@work.invalid")
    assert store.allowed_hosts("email_work") == ["work.example"]
    # on-disk format is the object form, values.json still 0600
    raw = json.loads((tmp_path / "profile" / "values.json").read_text(encoding="utf-8"))
    assert raw["email_work"] == {"value": "c@work.invalid", "allowed_hosts": ["work.example"]}
    assert raw["email"] == "a@example.invalid"  # untouched legacy entry stays as-is
    # delete keeps other entries' scopes intact
    assert store.delete("name") is True
    assert store.allowed_hosts("email_work") == ["work.example"]


# --- enforcement level ---


def _validated(raw: dict[str, Any]) -> Job:
    return validate_job(raw, allow_login=True, allowed_hosts=["*"])


def test_enforce_allows_matching_and_subdomain_host(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")
    profiles.set_value("email", "a@example.invalid", allowed_hosts=["example.de"])
    job = _validated(_form_job(url="https://www.example.de/form"))
    # 127.0.0.1 form url would be denied; use the https URL job
    enforce_ref_host_scoping(job, profile_store=profiles)
    job2 = _validated(_form_job(job_id="s2", url="https://example.de/form"))
    enforce_ref_host_scoping(job2, profile_store=profiles)


def test_enforce_rejects_other_host_with_taxonomy_and_details(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")
    profiles.set_value("name", "Erika", allowed_hosts=["127.0.0.1"])
    job = _validated(_form_job())  # host 127.0.0.1 -> allowed
    enforce_ref_host_scoping(job, profile_store=profiles)
    bad = _validated(_form_job(job_id="s3", url="https://other.example/form"))
    with pytest.raises(RefHostNotAllowed) as exc_info:
        enforce_ref_host_scoping(bad, profile_store=profiles)
    assert exc_info.value.taxonomy == "ref_host_not_allowed"
    assert exc_info.value.details["kind"] == "value_ref"
    assert exc_info.value.details["ref"] == "name"
    assert exc_info.value.details["host"] == "other.example"


def test_enforce_uses_step_goto_host_for_step_value_refs(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")
    profiles.set_value("q", "x", allowed_hosts=["127.0.0.1"])
    raw = _browse_job(
        steps=[
            {"action": "goto", "url": "https://other.example/x"},
            {"action": "fill", "selector": "#q", "value_ref": "q"},
        ]
    )
    job = _validated(raw)
    with pytest.raises(RefHostNotAllowed):
        enforce_ref_host_scoping(job, profile_store=profiles)


def test_enforce_credential_ref_scoping(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")
    creds = CredentialStore(tmp_path / "c.enc")
    creds.set("router", "u", "p", allowed_hosts=["192.168.0.1"])
    auth = {
        "credential_ref": "router",
        "username_selector": "#u",
        "password_selector": "#p",
        "submit_selector": "#s",
        "success_text": "ok",
    }
    ok_job = _validated(_form_job(url="http://192.168.0.1/", auth=auth))
    enforce_ref_host_scoping(ok_job, profile_store=profiles, credential_store=creds)
    bad_job = _validated(_form_job(job_id="s4", url="http://10.9.9.9/", auth=auth))
    with pytest.raises(RefHostNotAllowed) as exc_info:
        enforce_ref_host_scoping(bad_job, profile_store=profiles, credential_store=creds)
    assert exc_info.value.details["kind"] == "credential_ref"


def test_enforce_resolves_site_profile_to_vault_ref(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")
    profiles.set_value("email_work", "b@work.invalid", allowed_hosts=["mail.work.example"])
    sps = SiteProfileStore(tmp_path / "profile")
    sps.set_mapping("arbeit", "default", "email", "email_work")
    raw = _form_job(
        job_id="s5",
        url="https://mail.work.example/login",
        profile="arbeit",
        fields=[{"selector": "#mail", "value_ref": "email"}],
    )
    job = _validated(raw)
    enforce_ref_host_scoping(job, profile_store=profiles, site_profiles=sps)  # ok
    raw_bad = _form_job(
        job_id="s6",
        url="https://other.example/",
        profile="arbeit",
        fields=[{"selector": "#mail", "value_ref": "email"}],
    )
    job_bad = _validated(raw_bad)
    with pytest.raises(RefHostNotAllowed) as exc_info:
        enforce_ref_host_scoping(job_bad, profile_store=profiles, site_profiles=sps)
    assert exc_info.value.details["ref"] == "email_work"  # resolved vault ref, not logical


def test_enforce_skips_unknown_refs(tmp_path: Path) -> None:
    profiles = ProfileStore(tmp_path / "profile")  # empty
    job = _validated(_form_job())
    enforce_ref_host_scoping(
        job, profile_store=profiles
    )  # no raise; runtime -> profile_value_missing


# --- run_job integration: rejected before any browser starts ---


def test_run_job_rejects_scoped_ref_before_browser_launch(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import pagerunner.runner as runner_mod

    store.set_value("name", "Erika", allowed_hosts=["other.example"])  # job host is 127.0.0.1

    def _no_browser(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("browser must not start for ref_host_not_allowed")

    monkeypatch.setattr(runner_mod.BrowserSession, "launch", classmethod(_no_browser))
    result = run_job(_form_job(), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "ref_host_not_allowed"
    assert result.error.details["ref"] == "name"
    assert result.screenshot is None

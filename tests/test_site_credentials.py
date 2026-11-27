"""B-49: host -> credential_ref mapping (site_credentials.json) + auto-resolution in jobs.

A job may omit auth.credential_ref; the runner resolves it from the job URL's host
(longest-suffix match, then "default"). Explicit ref wins; B-46 scope applies to the
resolved ref. Names only — values never leave the encrypted credential store.
"""

from __future__ import annotations

import os
import random
import stat
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import Settings
from pagerunner.errors import JobRejected, RefHostNotAllowed, RunnerError
from pagerunner.inbound.validator import (
    enforce_ref_host_scoping,
    resolve_auth_ref,
    validate_job,
)
from pagerunner.runner import run_job
from pagerunner.session.credentials import CredentialStore
from pagerunner.session.profile import ProfileStore
from pagerunner.session.site_credentials import SiteCredentialStore


def _auth_job(**overrides: Any) -> dict[str, Any]:
    auth: dict[str, Any] = {
        "username_selector": "#u",
        "password_selector": "#p",
        "submit_selector": "#s",
        "success_text": "ok",
    }
    auth.update(overrides.pop("auth", {}))
    raw: dict[str, Any] = {
        "job_id": "cred-0001",
        "type": "browse",
        "url": "http://192.168.0.17/",
        "timeout_s": 10,
        "auth": auth,
        "steps": [{"action": "wait_for_selector", "selector": "body"}],
    }
    raw.update(overrides)
    return raw


def _validated(raw: dict[str, Any]) -> Any:
    return validate_job(raw, allow_login=True, allowed_hosts=["*"])


# --- store ---


def test_store_resolve_longest_suffix_then_default(tmp_path: Path) -> None:
    store = SiteCredentialStore(tmp_path / "profile")
    assert store.resolve("192.168.0.17") is None
    store.set_mapping("default", "fallback")
    store.set_mapping("0.17", "wide")
    store.set_mapping("192.168.0.17", "switch_17")
    assert store.resolve("192.168.0.17") == "switch_17"
    assert store.resolve("10.0.0.17") == "wide"  # suffix match on "0.17"
    assert store.resolve("example.com") == "fallback"
    assert store.delete_mapping("0.17") is True
    assert store.resolve("10.0.0.17") == "fallback"
    assert store.delete_mapping("0.17") is False
    assert stat.S_IMODE(os.stat(store._file).st_mode) == 0o600


# --- resolution ---


def test_resolve_auth_ref_uses_mapping_and_explicit_wins(tmp_path: Path) -> None:
    sc = SiteCredentialStore(tmp_path / "profile")
    sc.set_mapping("192.168.0.17", "switch_17")
    job = _validated(_auth_job())  # no credential_ref in auth
    assert job.auth is not None and job.auth.credential_ref is None
    resolve_auth_ref(job, site_credentials=sc)
    assert job.auth.credential_ref == "switch_17"
    job2 = _validated(_auth_job(auth={"credential_ref": "explicit"}))
    resolve_auth_ref(job2, site_credentials=sc)
    assert job2.auth is not None and job2.auth.credential_ref == "explicit"


def test_resolve_auth_ref_without_mapping_is_job_rejected(tmp_path: Path) -> None:
    sc = SiteCredentialStore(tmp_path / "profile")
    job = _validated(_auth_job())
    with pytest.raises(JobRejected) as exc_info:
        resolve_auth_ref(job, site_credentials=sc)
    assert exc_info.value.taxonomy == "job_rejected"
    assert exc_info.value.details["host"] == "192.168.0.17"


def test_b46_scope_applies_to_resolved_ref(tmp_path: Path) -> None:
    sc = SiteCredentialStore(tmp_path / "profile")
    sc.set_mapping("192.168.0.17", "switch_17")
    creds = CredentialStore(tmp_path / "c.enc")
    creds.set("switch_17", "admin", "pw", allowed_hosts=["10.0.0.9"])  # NOT our host
    job = _validated(_auth_job())
    resolve_auth_ref(job, site_credentials=sc)
    assert job.auth is not None and job.auth.credential_ref == "switch_17"
    with pytest.raises(RefHostNotAllowed) as exc_info:
        enforce_ref_host_scoping(
            job, profile_store=ProfileStore(tmp_path / "profile"), credential_store=creds
        )
    assert exc_info.value.details["ref"] == "switch_17"


# --- run_job integration ---


def test_run_job_auth_without_ref_resolves_and_passes_enforcement(
    settings: Settings, store: ProfileStore, rng: random.Random, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pagerunner.runner as runner_mod

    creds = CredentialStore(settings.credentials_store)
    creds.set("switch_17", "admin", "pw", allowed_hosts=["192.168.0.17"])
    SiteCredentialStore(settings.profile_dir).set_mapping("192.168.0.17", "switch_17")

    def _stub_launch(*args: Any, **kwargs: Any) -> Any:
        raise RunnerError("browser stub reached")  # proves: validation+resolution+scope passed

    monkeypatch.setattr(runner_mod.BrowserSession, "launch", classmethod(_stub_launch))
    result = run_job(_auth_job(), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "runner_error"
    assert "browser stub reached" in result.error.message


def test_run_job_auth_without_ref_and_without_mapping_fails_fast(
    settings: Settings, store: ProfileStore, rng: random.Random, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pagerunner.runner as runner_mod

    def _no_browser(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("browser must not start")

    monkeypatch.setattr(runner_mod.BrowserSession, "launch", classmethod(_no_browser))
    result = run_job(_auth_job(), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "job_rejected"
    assert result.error.details["host"] == "192.168.0.17"

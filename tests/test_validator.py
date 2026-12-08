from __future__ import annotations

from typing import Any

import pytest

from pagerunner.errors import JobRejected
from pagerunner.inbound.validator import validate_job


def _job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "j-1",
        "type": "form_submit",
        "url": "https://example.com/form",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#go",
        "success_text": "ok",
    }
    raw.update(overrides)
    return raw


def _auth_job(**overrides: Any) -> dict[str, Any]:
    raw = _job(
        url="https://example.com/login",
        fields=[],
        submit_selector=None,
        auth={
            "credential_ref": "site_admin",
            "username_selector": "#u",
            "password_selector": "#p",
            "submit_selector": "#login",
            "success_url_contains": "dashboard",
        },
    )
    raw.update(overrides)
    return raw


def test_valid_job_passes() -> None:
    assert validate_job(_job()).job_id == "j-1"


def test_password_value_ref_still_rejected() -> None:
    raw = _job()
    raw["fields"] = [{"selector": "#pw", "value_ref": "password"}]
    with pytest.raises(JobRejected, match="credential-like"):
        validate_job(raw)


def test_stage_c1_banking_always_rejected_even_with_login() -> None:
    with pytest.raises(JobRejected, match="stage C1"):
        validate_job(_auth_job(url="https://bank.example.invalid/online-banking"), allow_login=True)


def test_login_job_rejected_when_c2_disabled() -> None:
    with pytest.raises(JobRejected, match="stage C2 disabled"):
        validate_job(_auth_job(), allow_login=False)


def test_login_job_allowed_with_star_allowlist() -> None:
    job = validate_job(_auth_job(), allow_login=True, allowed_hosts=["*"])
    assert job.auth is not None
    assert job.auth.credential_ref == "site_admin"


def test_login_job_host_not_in_allowlist() -> None:
    with pytest.raises(JobRejected, match="not allowed"):
        validate_job(_auth_job(), allow_login=True, allowed_hosts=["home.local"])


def test_login_job_host_allowed_by_entry() -> None:
    job = validate_job(
        _auth_job(url="https://ui.home.local/login"),
        allow_login=True,
        allowed_hosts=["home.local"],
    )
    assert "ui.home.local" in str(job.url)


def test_plain_http_rejected_for_public_hosts() -> None:
    with pytest.raises(JobRejected, match="http"):
        validate_job(_job(url="http://example.com/form"))


def test_http_allowed_for_private_hosts() -> None:
    job = validate_job(_job(url="http://192.168.1.10/admin"))
    assert str(job.url).startswith("http://192.168.1.10")


def test_http_allowed_for_localhost() -> None:
    job = validate_job(_job(url="http://127.0.0.1:8765/index.html"))
    assert str(job.url).startswith("http://127.0.0.1")


def test_schema_error_is_job_rejected() -> None:
    raw = _job()
    raw.pop("submit_selector")
    with pytest.raises(JobRejected) as exc_info:
        validate_job(raw)
    assert exc_info.value.taxonomy == "job_rejected"
    assert "errors" in exc_info.value.details


def test_auth_block_requires_success_signal() -> None:
    raw = _auth_job()
    raw["auth"].pop("success_url_contains")
    with pytest.raises(JobRejected):
        validate_job(raw, allow_login=True)


def test_screenshot_job_allowed_for_public_https() -> None:
    job = validate_job(
        {"job_id": "shot-9", "type": "screenshot", "url": "https://rp-online.de"},
        allow_login=True,
        allowed_hosts=["*"],
    )
    assert job.type == "screenshot"


def test_screenshot_job_still_blocked_for_banking() -> None:
    with pytest.raises(JobRejected) as excinfo:
        validate_job(
            {"job_id": "shot-10", "type": "screenshot", "url": "https://bank.example/payment"},
            allow_login=True,
            allowed_hosts=["*"],
        )
    assert "stage C1" in str(excinfo.value)


def test_screenshot_job_plain_http_rejected_for_public_host() -> None:
    with pytest.raises(JobRejected):
        validate_job({"job_id": "shot-11", "type": "screenshot", "url": "http://example.com"})


def test_auth_block_accepts_success_any_change_without_text_or_url() -> None:
    raw = _auth_job()
    raw["auth"].pop("success_url_contains")
    raw["auth"]["success_any_change"] = True
    job = validate_job(raw, allow_login=True)
    assert job.auth is not None and job.auth.success_any_change


def test_auth_block_still_rejected_without_any_success_signal() -> None:
    raw = _auth_job()
    raw["auth"].pop("success_url_contains")
    with pytest.raises(JobRejected):
        validate_job(raw, allow_login=True)


def test_monitor_job_allowed_for_public_https() -> None:
    job = validate_job({"job_id": "mon-9", "type": "monitor", "url": "https://example.com/prices"})
    assert job.type == "monitor"


def test_monitor_job_still_blocked_for_banking() -> None:
    from pagerunner.errors import JobRejected

    with pytest.raises(JobRejected, match="stage C1"):
        validate_job({"job_id": "mon-10", "type": "monitor", "url": "https://bank.example/payment"})

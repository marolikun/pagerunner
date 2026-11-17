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


def test_valid_job_passes() -> None:
    assert validate_job(_job()).job_id == "j-1"


def test_stage_c_rejects_password_value_ref() -> None:
    raw = _job()
    raw["fields"] = [{"selector": "#pw", "value_ref": "password"}]
    with pytest.raises(JobRejected, match="stage C"):
        validate_job(raw)


def test_stage_c_rejects_login_url() -> None:
    with pytest.raises(JobRejected, match="stage C"):
        validate_job(_job(url="https://example.com/login"))


def test_stage_c_rejects_banking_url() -> None:
    with pytest.raises(JobRejected, match="stage C"):
        validate_job(_job(url="https://bank.example.invalid/online-banking"))


def test_plain_http_rejected_for_remote_hosts() -> None:
    with pytest.raises(JobRejected, match="http"):
        validate_job(_job(url="http://example.com/form"))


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

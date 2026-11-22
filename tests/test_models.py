from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from pagerunner.models import ErrorPayload, Job, Result


def _valid_job_raw() -> dict[str, object]:
    return {
        "job_id": "job-123",
        "type": "form_submit",
        "url": "https://example.com/form",
        "cookie_banner_selector": "#accept",
        "fields": [{"selector": "#email", "value_ref": "email"}],
        "submit_selector": "#submit",
        "success_text": "Danke",
        "timeout_s": 60,
    }


def test_job_parses_and_roundtrips() -> None:
    job = Job.model_validate(_valid_job_raw())
    assert job.job_id == "job-123"
    assert Job.model_validate_json(job.model_dump_json()) == job


def test_job_requires_success_signal() -> None:
    raw = _valid_job_raw()
    raw.pop("success_text")
    with pytest.raises(ValidationError):
        Job.model_validate(raw)


def test_job_rejects_unsafe_job_id() -> None:
    raw = _valid_job_raw()
    raw["job_id"] = "bad id; rm -rf"
    with pytest.raises(ValidationError):
        Job.model_validate(raw)


def test_result_serializes_to_json() -> None:
    now = datetime.now(UTC)
    result = Result(
        job_id="job-123",
        status="failed",
        error=ErrorPayload(taxonomy="selector_not_found", message="missing", job_id="job-123"),
        screenshot="/tmp/a.png",
        started_at=now,
        finished_at=now,
    )
    payload = result.model_dump(mode="json")
    assert payload["status"] == "failed"
    assert payload["error"]["taxonomy"] == "selector_not_found"
    assert result.duration_s >= 0


def test_screenshot_job_needs_no_form_or_signal() -> None:
    raw = {"job_id": "shot-1", "type": "screenshot", "url": "https://example.com"}
    job = Job.model_validate(raw)
    assert job.type == "screenshot"


def test_screenshot_job_rejects_form_steps_and_auth() -> None:
    base = {"job_id": "shot-2", "type": "screenshot", "url": "https://example.com"}
    with pytest.raises(ValidationError):
        Job.model_validate({**base, "fields": [{"selector": "#a", "value_ref": "a"}]})
    with pytest.raises(ValidationError):
        Job.model_validate(
            {
                **base,
                "auth": {
                    "credential_ref": "x",
                    "username_selector": "#u",
                    "password_selector": "#p",
                    "submit_selector": "#s",
                    "success_text": "ok",
                },
            }
        )


def test_screenshot_job_accepts_viewport_jpeg_options() -> None:
    raw = {
        "job_id": "shot-3",
        "type": "screenshot",
        "url": "https://example.com",
        "full_page": False,
        "image_format": "jpeg",
        "image_quality": 60,
    }
    job = Job.model_validate(raw)
    assert job.full_page is False and job.image_format == "jpeg" and job.image_quality == 60


def test_accept_cookies_defaults_to_true() -> None:
    base = {"type": "screenshot", "url": "https://example.com"}
    assert Job.model_validate({"job_id": "c-1", **base}).accept_cookies is True
    raw2 = {"job_id": "c-2", "accept_cookies": False, **base}
    assert Job.model_validate(raw2).accept_cookies is False


def test_viewport_defaults_and_override() -> None:
    base = {"job_id": "vp-1", "type": "screenshot", "url": "https://example.com"}
    job = Job.model_validate(base)
    assert (job.viewport_width, job.viewport_height) == (1280, 800)
    job2 = Job.model_validate(
        {**base, "job_id": "vp-2", "viewport_width": 640, "viewport_height": 400}
    )
    assert (job2.viewport_width, job2.viewport_height) == (640, 400)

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


def test_auth_username_selector_optional_for_password_only_login() -> None:
    raw = _valid_job_raw()
    raw["auth"] = {
        "credential_ref": "switch_17",
        "password_selector": "input[name=password]",
        "submit_selector": "input.button",
        "success_url_contains": "/",
    }
    job = Job.model_validate(raw)
    assert job.auth is not None
    assert job.auth.username_selector is None


def test_auth_success_any_change_counts_as_success_signal() -> None:
    raw = _valid_job_raw()
    raw["auth"] = {
        "credential_ref": "switch_17",
        "password_selector": "#p",
        "submit_selector": "#go",
        "success_any_change": True,
    }
    job = Job.model_validate(raw)
    assert job.auth is not None and job.auth.success_any_change


def test_auth_logout_and_isolate_session_fields() -> None:
    raw = _valid_job_raw()
    raw["auth"] = {
        "credential_ref": "switch_17",
        "password_selector": "#p",
        "submit_selector": "#go",
        "success_any_change": True,
        "logout_url": "/logoff.htm",
        "logout_selector": "#logout",
        "isolate_session": True,
    }
    job = Job.model_validate(raw)
    assert job.auth is not None
    assert job.auth.logout_url == "/logoff.htm"
    assert job.auth.logout_selector == "#logout"
    assert job.auth.isolate_session is True


def test_credential_ref_with_dots_still_rejected() -> None:
    from pagerunner.models.job import REF_NAME_PATTERN

    raw = _valid_job_raw()
    raw["auth"] = {
        "credential_ref": "192.168.0.17",
        "password_selector": "#p",
        "submit_selector": "#go",
        "success_url_contains": "/",
    }
    with pytest.raises(ValidationError):
        Job.model_validate(raw)
    assert REF_NAME_PATTERN == r"^[A-Za-z0-9_-]+$"


def test_result_session_released_field() -> None:
    result = Result.model_validate(
        {
            "job_id": "j-1",
            "status": "success",
            "started_at": "2026-11-28T05:00:00+00:00",
            "finished_at": "2026-11-28T05:00:14+00:00",
            "session_released": "true",
        }
    )
    assert result.session_released == "true"
    plain = Result.model_validate(
        {
            "job_id": "j-2",
            "status": "success",
            "started_at": "2026-11-28T05:00:00+00:00",
            "finished_at": "2026-11-28T05:00:14+00:00",
        }
    )
    assert plain.session_released is None


# --- B-62: form_submit success OR-chain + idempotency guard ---


def test_form_submit_success_any_change_alone_is_valid() -> None:
    raw = _valid_job_raw()
    raw.pop("success_text")
    raw["success_any_change"] = True
    job = Job.model_validate(raw)
    assert job.success_any_change is True


def test_form_submit_skip_if_text_visible_field() -> None:
    raw = _valid_job_raw()
    raw["skip_if_text_visible"] = "Jetzt fehlt nur noch ein Klick"
    job = Job.model_validate(raw)
    assert job.skip_if_text_visible == "Jetzt fehlt nur noch ein Klick"


def test_form_submit_success_signal_error_mentions_any_change() -> None:
    raw = _valid_job_raw()
    raw.pop("success_text")
    with pytest.raises(ValidationError, match="success_any_change"):
        Job.model_validate(raw)


def test_form_submit_steps_error_points_to_browse() -> None:
    raw = _valid_job_raw()
    raw["steps"] = [{"action": "goto", "url": "https://example.com"}]
    with pytest.raises(ValidationError, match='use type "browse"'):
        Job.model_validate(raw)


def test_auth_signal_error_mentions_own_signal() -> None:
    raw = _valid_job_raw()
    raw["auth"] = {"password_selector": "#pw", "submit_selector": "#go"}
    with pytest.raises(ValidationError, match="OWN success signal"):
        Job.model_validate(raw)

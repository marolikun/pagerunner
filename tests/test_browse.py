from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pagerunner.errors import JobRejected
from pagerunner.inbound.validator import validate_job
from pagerunner.models.job import BrowseStep, Job


def _browse_job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "b-1",
        "type": "browse",
        "url": "https://example.com/start",
        "steps": [
            {"action": "goto", "url": "https://example.com/a"},
            {"action": "click", "selector": "#go"},
            {"action": "fill", "selector": "#q", "value_ref": "name"},
            {"action": "check", "selector": "#agree"},
            {"action": "wait_for_selector", "selector": "#result"},
            {"action": "wait_for_text", "text": "Treffer"},
            {"action": "scroll"},
            {"action": "screenshot"},
            {"action": "press", "key": "Enter"},
        ],
    }
    raw.update(overrides)
    return raw


# --- model / schema ---


def test_browse_job_valid() -> None:
    job = Job.model_validate(_browse_job())
    assert job.type == "browse"
    assert len(job.steps) == 9


def test_browse_requires_steps() -> None:
    with pytest.raises(ValidationError, match="at least one step"):
        Job.model_validate(_browse_job(steps=[]))


@pytest.mark.parametrize(
    ("step", "missing"),
    [
        ({"action": "goto"}, "url"),
        ({"action": "click"}, "selector"),
        ({"action": "fill", "selector": "#q"}, "value_ref"),
        ({"action": "wait_for_selector"}, "selector"),
        ({"action": "wait_for_text"}, "text"),
        ({"action": "press"}, "key"),
    ],
)
def test_step_requires_its_fields(step: dict[str, Any], missing: str) -> None:
    with pytest.raises(ValidationError, match=missing):
        BrowseStep.model_validate(step)


def test_screenshot_job_rejects_steps() -> None:
    with pytest.raises(ValidationError, match="must not define"):
        Job.model_validate(
            {
                "job_id": "s-1",
                "type": "screenshot",
                "url": "https://example.com",
                "steps": [{"action": "click", "selector": "#a"}],
            }
        )


def test_form_submit_rejects_steps() -> None:
    with pytest.raises(ValidationError, match="must not define steps"):
        Job.model_validate(
            {
                "job_id": "f-1",
                "type": "form_submit",
                "url": "https://example.com",
                "fields": [{"selector": "#n", "value_ref": "name"}],
                "submit_selector": "#s",
                "success_text": "ok",
                "steps": [{"action": "click", "selector": "#a"}],
            }
        )


def test_browse_rejects_form_fields() -> None:
    with pytest.raises(ValidationError, match="use steps"):
        Job.model_validate(
            _browse_job(fields=[{"selector": "#n", "value_ref": "name"}], submit_selector="#s")
        )


def test_browse_auth_needs_success_signal() -> None:
    auth: dict[str, Any] = {
        "credential_ref": "router",
        "username_selector": "#u",
        "password_selector": "#p",
        "submit_selector": "#l",
    }
    with pytest.raises(ValidationError, match="success_text or success_url_contains"):
        Job.model_validate(_browse_job(auth=auth))
    job = Job.model_validate(_browse_job(auth={**auth, "success_url_contains": "home"}))
    assert job.auth is not None


def test_contract_json_matches_model() -> None:
    disk = json.loads(
        (Path(__file__).resolve().parents[1] / "docs" / "contracts" / "job.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert Job.model_json_schema() == disk


# --- validator policy ---


def test_validate_browse_ok() -> None:
    job = validate_job(_browse_job())
    assert job.type == "browse"


def test_browse_c1_rejected_in_job_url_and_goto_step() -> None:
    with pytest.raises(JobRejected, match="stage C1"):
        validate_job(_browse_job(url="https://example.com/online-banking"))
    with pytest.raises(JobRejected, match="stage C1"):
        validate_job(
            _browse_job(
                steps=[
                    {"action": "goto", "url": "https://bank.example.invalid/payment/x"},
                    {"action": "screenshot"},
                ]
            )
        )


def test_browse_plain_http_rejected_for_public_goto_but_allowed_for_loopback() -> None:
    with pytest.raises(JobRejected, match="plain http"):
        validate_job(
            _browse_job(
                steps=[
                    {"action": "goto", "url": "http://example.com/x"},
                    {"action": "screenshot"},
                ]
            )
        )
    job = validate_job(
        _browse_job(
            steps=[
                {"action": "goto", "url": "http://127.0.0.1:8765/news.html"},
                {"action": "screenshot"},
            ]
        )
    )
    assert job.steps[0].url is not None


def test_browse_forbidden_value_ref_in_step_rejected() -> None:
    with pytest.raises(JobRejected, match="credential-like"):
        validate_job(
            _browse_job(
                steps=[
                    {"action": "fill", "selector": "#p", "value_ref": "password"},
                    {"action": "screenshot"},
                ]
            )
        )


def _auth_browse(**overrides: Any) -> dict[str, Any]:
    return _browse_job(
        url="http://192.168.1.1/",
        auth={
            "credential_ref": "router",
            "username_selector": "#u",
            "password_selector": "#p",
            "submit_selector": "#l",
            "success_url_contains": "home",
        },
        **overrides,
    )


def test_browse_auth_rejected_when_c2_disabled() -> None:
    with pytest.raises(JobRejected, match="stage C2 disabled"):
        validate_job(_auth_browse(), allow_login=False)


def test_browse_auth_host_allowlist() -> None:
    with pytest.raises(JobRejected, match="host not allowed"):
        validate_job(_auth_browse(), allow_login=True, allowed_hosts=["fritz.box"])
    job = validate_job(_auth_browse(), allow_login=True, allowed_hosts=["192.168.1.1"])
    assert job.type == "browse"
    assert job.auth is not None

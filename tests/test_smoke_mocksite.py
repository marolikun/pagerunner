from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import Settings
from pagerunner.runner import run_job
from pagerunner.session.profile import ProfileStore

pytestmark = pytest.mark.integration


def _job(base: str, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "job_id": "smoke-0001",
        "type": "form_submit",
        "url": f"{base}/index.html",
        "cookie_banner_selector": "#cookie-accept",
        "fields": [
            {"selector": "#name", "value_ref": "name"},
            {"selector": "#email", "value_ref": "email"},
            {"selector": "#message", "value_ref": "message"},
        ],
        "submit_selector": "#submit",
        "success_text": "Vielen Dank",
    }
    job.update(overrides)
    return job


def test_form_submit_success(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(_job(mocksite_base), settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_broken_selector_reports_selector_not_found(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(
        _job(mocksite_base, url=f"{mocksite_base}/broken.html", job_id="smoke-broken"),
        settings,
        store=store,
        rng=rng,
    )
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "selector_not_found"
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_unsolvable_captcha_reports_stage_b_required(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _job(
        mocksite_base,
        url=f"{mocksite_base}/captcha.html",
        job_id="smoke-captcha",
        captcha={
            "selector": "#captcha-box",
            "kind": "checkbox",
            "challenge_selector": "#captcha-challenge",
        },
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "stage_b_required"

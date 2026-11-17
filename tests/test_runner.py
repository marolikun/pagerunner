from __future__ import annotations

import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pagerunner.config import Settings
from pagerunner.errors import SelectorNotFound, StageBRequired
from pagerunner.runner import _failure_result, run_job
from pagerunner.session.profile import ProfileStore


def _job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "unit-0001",
        "type": "form_submit",
        "url": "http://127.0.0.1:1/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "ok",
        "timeout_s": 10,
    }
    raw.update(overrides)
    return raw


def test_stage_c_job_is_rejected_without_browser(settings: Settings, rng: random.Random) -> None:
    raw = _job()
    raw["fields"] = [{"selector": "#pw", "value_ref": "password"}]
    result = run_job(raw, settings, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "job_rejected"
    assert result.screenshot is None


def test_browser_launch_failure_returns_failed_result_not_crash(
    settings: Settings, store: ProfileStore, rng: random.Random, tmp_path: Path
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory", encoding="utf-8")
    broken_settings = Settings(
        profile_dir=blocker,
        artifact_dir=tmp_path / "artifacts",
        headless=True,
        job_timeout_s=10,
    )
    result = run_job(_job(), broken_settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "runner_error"


def test_failure_result_carries_screenshot_from_details() -> None:
    error = SelectorNotFound("missing", details={"screenshot": "/tmp/shot.png"})
    result = _failure_result("j-1", error, datetime.now(UTC))
    assert result.status == "failed"
    assert result.screenshot == "/tmp/shot.png"
    assert result.error is not None
    assert result.error.screenshot == "/tmp/shot.png"


def test_failure_result_maps_stage_b_taxonomies() -> None:
    result = _failure_result("j-2", StageBRequired("captcha"), datetime.now(UTC))
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "stage_b_required"

from __future__ import annotations

import random
import stat
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError

from pagerunner.errors import NetworkFailure, PageStructureChanged
from pagerunner.executor.steps.browse import _run_step
from pagerunner.models.job import BrowseStep, Job
from pagerunner.session.profile import ProfileStore


class FakeAPIResponse:
    def __init__(self, status: int, body: str) -> None:
        self.status = status
        self._body = body

    def text(self) -> str:
        return self._body


class FakeRequestContext:
    def __init__(self, response: FakeAPIResponse | None = None, error: Exception | None = None):
        self.response = response or FakeAPIResponse(200, "posted:ok")
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def fetch(self, url: str, **kwargs: Any) -> FakeAPIResponse:
        self.calls.append({"url": url, **kwargs})
        if self.error is not None:
            raise self.error
        return self.response


class FakeContext:
    def __init__(self, request: FakeRequestContext) -> None:
        self.request = request


class FakePage:
    def __init__(self, url: str, request: FakeRequestContext) -> None:
        self.url = url
        self.context = FakeContext(request)
        self.frames: list[Any] = []


def _job() -> Job:
    return Job.model_validate(
        {
            "job_id": "post-1",
            "type": "browse",
            "url": "http://127.0.0.1:8765/index.html",
            "steps": [{"action": "post", "url": "/x"}],
        }
    )


def _step(**overrides: Any) -> BrowseStep:
    raw: dict[str, Any] = {"action": "post", "url": "/port_set.cgi?g_port_state=0xEF"}
    raw.update(overrides)
    return BrowseStep.model_validate(raw)


def test_post_step_sends_request_and_records_extract(tmp_path: Path) -> None:
    request = FakeRequestContext(FakeAPIResponse(200, "ok:port set"))
    page = FakePage("http://127.0.0.1:8765/index.html", request)
    extracts: list[dict[str, Any]] = []
    store = ProfileStore(tmp_path / "profile")
    _run_step(
        page,  # type: ignore[arg-type]
        _step(body="g_port_state=0xEF", expect_status=200, expect_text="port"),
        _job(),
        store,
        random.Random(1),
        1,
        extracts=extracts,
        artifact_dir=tmp_path / "artifacts",
    )
    call = request.calls[0]
    # relative URL resolved against the current page
    assert call["url"] == "http://127.0.0.1:8765/port_set.cgi?g_port_state=0xEF"
    assert call["method"] == "POST"
    assert call["data"] == "g_port_state=0xEF"
    assert call["headers"]["Content-Type"] == "application/x-www-form-urlencoded"
    rec = extracts[0]
    assert rec["what"] == "post"
    assert rec["status"] == 200
    # query string stripped from the reported URL (anti-leak, like final_url)
    assert rec["url"] == "http://127.0.0.1:8765/port_set.cgi"
    assert rec["preview"] == "ok:port set"
    art = Path(rec["path"])
    assert art.is_file()
    assert stat.S_IMODE(art.stat().st_mode) == 0o600
    assert "status=200" in art.read_text(encoding="utf-8")


def test_post_step_custom_method_and_content_type(tmp_path: Path) -> None:
    request = FakeRequestContext(FakeAPIResponse(204, ""))
    page = FakePage("http://127.0.0.1:8765/", request)
    _run_step(
        page,  # type: ignore[arg-type]
        _step(
            url="http://127.0.0.1:8765/api/x",
            method="PUT",
            body='{"a":1}',
            content_type="application/json",
            expect_status=204,
        ),
        _job(),
        ProfileStore(tmp_path / "p"),
        random.Random(1),
        1,
        extracts=[],
    )
    call = request.calls[0]
    assert call["method"] == "PUT"
    assert call["headers"]["Content-Type"] == "application/json"


def test_post_step_http_error_raises_network_failure(tmp_path: Path) -> None:
    request = FakeRequestContext(FakeAPIResponse(500, "boom"))
    page = FakePage("http://127.0.0.1:8765/", request)
    with pytest.raises(NetworkFailure, match="HTTP 500"):
        _run_step(
            page,  # type: ignore[arg-type]
            _step(),
            _job(),
            ProfileStore(tmp_path / "p"),
            random.Random(1),
            1,
            extracts=[],
        )


def test_post_step_expect_status_mismatch(tmp_path: Path) -> None:
    request = FakeRequestContext(FakeAPIResponse(403, "forbidden"))
    page = FakePage("http://127.0.0.1:8765/", request)
    with pytest.raises(PageStructureChanged, match="expected HTTP 200, got 403"):
        _run_step(
            page,  # type: ignore[arg-type]
            _step(expect_status=200),
            _job(),
            ProfileStore(tmp_path / "p"),
            random.Random(1),
            1,
            extracts=[],
        )


def test_post_step_expect_text_mismatch(tmp_path: Path) -> None:
    request = FakeRequestContext(FakeAPIResponse(200, "all good"))
    page = FakePage("http://127.0.0.1:8765/", request)
    with pytest.raises(PageStructureChanged, match="expected text"):
        _run_step(
            page,  # type: ignore[arg-type]
            _step(expect_text="port set"),
            _job(),
            ProfileStore(tmp_path / "p"),
            random.Random(1),
            1,
            extracts=[],
        )


def test_post_step_request_error_raises_network_failure(tmp_path: Path) -> None:
    request = FakeRequestContext(error=PlaywrightError("connection refused"))
    page = FakePage("http://127.0.0.1:8765/", request)
    with pytest.raises(NetworkFailure, match="request to .* failed"):
        _run_step(
            page,  # type: ignore[arg-type]
            _step(),
            _job(),
            ProfileStore(tmp_path / "p"),
            random.Random(1),
            1,
            extracts=[],
        )


# --- model guards (B-59) ---


def test_post_step_rejects_value_ref() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="no value_ref"):
        BrowseStep.model_validate({"action": "post", "url": "/x", "value_ref": "password"})


def test_post_step_requires_url() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="requires 'url'"):
        BrowseStep.model_validate({"action": "post"})


def test_post_step_rejects_frame() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="frame"):
        BrowseStep.model_validate({"action": "post", "url": "/x", "frame": "0"})


def test_post_step_method_literal() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        BrowseStep.model_validate({"action": "post", "url": "/x", "method": "DELETE"})


# --- validator policy: post step URLs get the same stage-C guards as goto ---


def test_validate_post_step_c1_rejected() -> None:
    from pagerunner.errors import JobRejected
    from pagerunner.inbound.validator import validate_job

    raw = _job().model_dump(mode="json")
    raw["steps"] = [{"action": "post", "url": "https://bank.example/payment/port_set.cgi"}]
    with pytest.raises(JobRejected, match="stage C1"):
        validate_job(raw)


def test_validate_post_step_plain_http_public_host_rejected() -> None:
    from pagerunner.errors import JobRejected
    from pagerunner.inbound.validator import validate_job

    raw = _job().model_dump(mode="json")
    raw["steps"] = [{"action": "post", "url": "http://example.com/port_set.cgi"}]
    with pytest.raises(JobRejected, match="plain http"):
        validate_job(raw)


def test_validate_post_step_loopback_ok() -> None:
    from pagerunner.inbound.validator import validate_job

    raw = _job().model_dump(mode="json")
    raw["steps"] = [{"action": "post", "url": "/port_set.cgi", "body": "a=1"}]
    job = validate_job(raw)
    assert job.steps[0].action == "post"

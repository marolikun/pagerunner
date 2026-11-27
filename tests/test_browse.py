from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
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


# --- B-40 extract step (DOM/text readback without screenshots) ---


def test_extract_step_requires_what() -> None:
    with pytest.raises(ValidationError, match="what"):
        BrowseStep.model_validate({"action": "extract"})


def test_extract_step_rejects_value_ref() -> None:
    with pytest.raises(ValidationError, match="no value_ref"):
        BrowseStep.model_validate({"action": "extract", "what": "text", "value_ref": "name"})


@pytest.mark.parametrize("max_chars", [0, 200_001])
def test_extract_step_max_chars_bounds(max_chars: int) -> None:
    with pytest.raises(ValidationError):
        BrowseStep.model_validate({"action": "extract", "what": "html", "max_chars": max_chars})


def test_extract_step_valid_with_optional_selector() -> None:
    step = BrowseStep.model_validate(
        {"action": "extract", "what": "text", "max_chars": 500, "selector": "#main"}
    )
    assert step.what == "text" and step.max_chars == 500 and step.selector == "#main"


def test_validate_browse_with_extract_step_ok() -> None:
    job = validate_job(_browse_job(steps=[{"action": "extract", "what": "text"}]))
    assert job.steps[0].action == "extract"


class _FakeExtractLocator:
    def __init__(self, text: str, html: str, hang_html: bool = False) -> None:
        self._text, self._html = text, html
        self._hang_html = hang_html
        self.click_hangs = False
        self.filtered_with: dict[str, Any] | None = None
        self.first_used = False
        self.clicked = False

    def filter(self, **kwargs: Any) -> _FakeExtractLocator:
        self.filtered_with = kwargs
        return self

    @property
    def first(self) -> _FakeExtractLocator:
        self.first_used = True
        return self

    def wait_for(self, **kwargs: Any) -> None:
        return None

    def click(self, timeout: float | None = None) -> None:
        if self.click_hangs:
            raise PlaywrightTimeoutError("Timeout 12000ms exceeded")
        self.clicked = True

    def inner_text(self, timeout: float | None = None) -> str:
        return self._text

    def inner_html(self, timeout: float | None = None) -> str:
        if self._hang_html:
            raise PlaywrightTimeoutError("Timeout 15000ms exceeded")
        return self._html


class _FakeExtractPage:
    def __init__(self, text: str, html: str, hang_html: bool = False) -> None:
        self._text, self._html = text, html
        self._locator = _FakeExtractLocator(text, html, hang_html=hang_html)

    def inner_text(self, selector: str = "body", timeout: float | None = None) -> str:
        return self._text

    def content(self) -> str:
        return self._html

    def locator(self, selector: str) -> _FakeExtractLocator:
        return self._locator


def _extract_job(**step_overrides: Any) -> Job:
    step: dict[str, Any] = {"action": "extract", "what": "text"}
    step.update(step_overrides)
    return Job.model_validate(_browse_job(steps=[step]))


def test_run_step_extract_text_clamped_and_artifact_written(tmp_path: Path) -> None:
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = _extract_job(max_chars=50)
    page = _FakeExtractPage("x" * 500, "<html></html>")
    extracts: list[dict[str, Any]] = []
    _run_step(
        page,  # type: ignore[arg-type]
        job.steps[0],
        job,
        ProfileStore(tmp_path / "profile"),
        random.Random(1),
        1,
        extracts=extracts,
        artifact_dir=tmp_path / "artifacts",
    )
    assert len(extracts) == 1
    rec = extracts[0]
    assert rec["what"] == "text" and rec["step"] == 1
    assert rec["chars"] == 50 and rec["full_chars"] == 500 and rec["truncated"] is True
    assert len(rec["preview"]) == 50  # preview clamped to content, below preview cap
    assert rec["path"] is not None and Path(rec["path"]).is_file()
    # header line + exactly the clamped content run (the header's "text" also contains an x)
    assert ("x" * 50) in Path(rec["path"]).read_text(encoding="utf-8")
    assert ("x" * 51) not in Path(rec["path"]).read_text(encoding="utf-8")
    # page text/HTML can be sensitive (e.g. router config after C2 login) — owner-only
    import os
    import stat

    assert stat.S_IMODE(os.stat(rec["path"]).st_mode) == 0o600


def test_run_step_extract_html_whole_page_and_subtree(tmp_path: Path) -> None:
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = _extract_job(what="html")
    page = _FakeExtractPage("some text", "<html><body>hi</body></html>")
    extracts: list[dict[str, Any]] = []
    _run_step(
        page,  # type: ignore[arg-type]
        job.steps[0],
        job,
        ProfileStore(tmp_path / "profile"),
        random.Random(1),
        1,
        extracts=extracts,
    )
    assert extracts[0]["what"] == "html"
    assert extracts[0]["preview"] == "<html><body>hi</body></html>"
    assert extracts[0]["path"] is None  # no artifact_dir -> no file, inline only

    job_sel = _extract_job(what="text", selector="#main")
    extracts2: list[dict[str, Any]] = []
    _run_step(
        page,  # type: ignore[arg-type]
        job_sel.steps[0],
        job_sel,
        ProfileStore(tmp_path / "profile"),
        random.Random(1),
        1,
        extracts=extracts2,
    )
    assert extracts2[0]["selector"] == "#main"
    assert extracts2[0]["preview"] == "some text"  # subtree locator used


def test_run_step_extract_html_hang_fails_fast_with_taxonomy(tmp_path: Path) -> None:
    # live-seen on signin.auth.welt.de (2026-11-27): inner_html on the form hung until the
    # watchdog killed the browser — with the step timeout it must raise PageStructureChanged
    from pagerunner.errors import PageStructureChanged
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = _extract_job(what="html", selector="form")
    page = _FakeExtractPage("t", "h", hang_html=True)
    with pytest.raises(PageStructureChanged, match="extract 'html' timed out"):
        _run_step(
            page,  # type: ignore[arg-type]
            job.steps[0],
            job,
            ProfileStore(tmp_path / "profile"),
            random.Random(1),
            1,
            extracts=[],
        )


def test_run_step_extract_without_sink_raises() -> None:
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = _extract_job()
    page = _FakeExtractPage("t", "h")
    with pytest.raises(Exception, match="extracts sink"):
        _run_step(
            page,  # type: ignore[arg-type]
            job.steps[0],
            job,
            ProfileStore(Path("/tmp/whatever-profile")),
            random.Random(1),
            1,
        )


def test_wait_visible_resolves_first_visible_match(tmp_path: Path) -> None:
    # B-41: strict-mode multi-match must not fail — _wait_visible uses filter(visible=True).first
    from pagerunner.executor.steps.browse import _wait_visible

    job = _extract_job()
    step = BrowseStep.model_validate({"action": "click", "selector": "text=Anmelden"})
    page = _FakeExtractPage("t", "h")
    loc = _wait_visible(page, step, job)  # type: ignore[arg-type]
    assert page._locator.filtered_with == {"visible": True}
    assert page._locator.first_used is True
    assert loc is not None


def test_click_actionability_timeout_maps_to_page_structure_changed(tmp_path: Path) -> None:
    # B-41: an overlay-covered element must fail fast with a clear taxonomy, not hang
    from pagerunner.errors import PageStructureChanged
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = Job.model_validate(_browse_job(steps=[{"action": "click", "selector": "#covered"}]))
    page = _FakeExtractPage("t", "h")
    page._locator.click_hangs = True
    with pytest.raises(PageStructureChanged, match="not actionable"):
        _run_step(
            page,  # type: ignore[arg-type]
            job.steps[0],
            job,
            ProfileStore(tmp_path / "profile"),
            random.Random(1),
            1,
        )


def test_click_ok_uses_step_timeout(tmp_path: Path) -> None:
    from pagerunner.executor.steps.browse import _run_step
    from pagerunner.session.profile import ProfileStore

    job = Job.model_validate(
        _browse_job(steps=[{"action": "click", "selector": "#ok", "timeout_s": 7}])
    )
    page = _FakeExtractPage("t", "h")
    seen: dict[str, Any] = {}
    orig_click = page._locator.click

    def rec_click(timeout: float | None = None) -> None:
        seen["timeout"] = timeout
        orig_click(timeout=timeout)

    page._locator.click = rec_click  # type: ignore[method-assign]
    _run_step(
        page,  # type: ignore[arg-type]
        job.steps[0],
        job,
        ProfileStore(tmp_path / "profile"),
        random.Random(1),
        1,
    )
    assert page._locator.clicked is True
    assert seen["timeout"] == 7000  # step timeout_s forwarded as click actionability timeout

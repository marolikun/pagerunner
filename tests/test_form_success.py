"""B-62 unit tests: form_submit success OR-chain (_verify_success) and the
skip_if_text_visible idempotency guard, with a fake page + fake clock."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import cast

import pytest
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from pagerunner.errors import AlreadySubmitted, RunnerTimeout
from pagerunner.executor.steps.form_submit import (
    _check_not_already_submitted,
    _verify_success,
)
from pagerunner.models.job import Job


class _FakeLocator:
    def __init__(self, visible: bool) -> None:
        self._visible = visible

    def is_visible(self) -> bool:
        return self._visible

    def wait_for(self, state: str, timeout: float) -> None:
        if not self._visible:
            raise PlaywrightTimeoutError("fake timeout")


class _FakePage:
    def __init__(self, url: str, body: str, text_visible: bool, clock: list[float]) -> None:
        self.url = url
        self._body = body
        self._text_visible = text_visible
        self._clock = clock

    def get_by_text(self, text: str, exact: bool = False) -> SimpleNamespace:
        return SimpleNamespace(first=_FakeLocator(self._text_visible))

    def inner_text(self, selector: str, timeout: float = 0) -> str:
        return self._body

    def wait_for_timeout(self, ms: float) -> None:
        self._clock[0] += ms / 1000.0


def _page(url: str, body: str, text_visible: bool, clock: list[float]) -> Page:
    return cast(Page, _FakePage(url, body, text_visible, clock))


def _job(**overrides: object) -> Job:
    raw: dict[str, object] = {
        "job_id": "j-1",
        "type": "form_submit",
        "url": "https://x.example/form",
        "fields": [{"selector": "#e", "value_ref": "email"}],
        "submit_selector": "#s",
        "timeout_s": 10,
    }
    raw.update(overrides)
    return Job.model_validate(raw)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    c = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: c[0])
    return c


def test_verify_success_url_contains(clock: list[float]) -> None:
    page = _page("https://x.example/petition_done.html", "form", False, clock)
    _verify_success(page, _job(success_url_contains="petition_done"))


def test_verify_success_text(clock: list[float]) -> None:
    page = _page("https://x.example/form", "form", True, clock)
    _verify_success(page, _job(success_text="Danke"))


def test_verify_success_any_change_url(clock: list[float]) -> None:
    page = _page("https://x.example/done", "changed body", False, clock)
    before = ("https://x.example/form", "form")
    _verify_success(page, _job(success_any_change=True), before=before)


def test_verify_success_any_change_body_only(clock: list[float]) -> None:
    # device UIs often keep the URL: DOM change alone must count
    page = _page("https://x.example/form", "Jetzt fehlt nur noch ein Klick", False, clock)
    before = ("https://x.example/form", "form")
    _verify_success(page, _job(success_any_change=True), before=before)


def test_verify_success_timeout_lists_all_criteria(clock: list[float]) -> None:
    page = _page("https://x.example/form", "form", False, clock)
    with pytest.raises(
        RunnerTimeout, match="success_url_contains, success_text, success_any_change"
    ):
        _verify_success(
            page,
            _job(success_url_contains="done", success_text="Danke", success_any_change=True),
        )


def test_guard_raises_when_text_visible(clock: list[float]) -> None:
    page = _page("https://x.example/done", "...", True, clock)
    with pytest.raises(AlreadySubmitted, match="already visible"):
        _check_not_already_submitted(page, "Jetzt fehlt nur noch ein Klick")


def test_guard_passes_when_text_absent(clock: list[float]) -> None:
    page = _page("https://x.example/form", "form", False, clock)
    _check_not_already_submitted(page, "Jetzt fehlt nur noch ein Klick")

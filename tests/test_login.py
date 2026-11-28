from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from pagerunner.errors import LoginFailed, SelectorNotFound, SessionBlocked
from pagerunner.executor.steps.browse import _extract
from pagerunner.executor.steps.login import run_login
from pagerunner.executor.steps.session import release_device_session
from pagerunner.models.job import AuthStep, BrowseStep, Job
from pagerunner.session.credentials import CredentialStore


class FakeLocator:
    def __init__(self, page: FakePage, selector: str, missing: bool = False) -> None:
        self.page = page
        self.selector = selector
        self.missing = missing
        self.value = ""
        self.clicked = False

    def wait_for(self, **kwargs: Any) -> None:
        if self.missing:
            raise PlaywrightTimeoutError("timeout")

    def click(self, **kwargs: Any) -> None:
        self.clicked = True
        if self.page.on_submit is not None and self.selector == "#go":
            self.page.on_submit()

    def press(self, char: str) -> None:
        self.value += char

    def input_value(self) -> str:
        return self.value

    def inner_html(self, timeout: int | None = None) -> str:
        return self.page.html_text

    def filter(self, **kwargs: Any) -> FakeLocator:
        return self

    @property
    def first(self) -> FakeLocator:
        return self


class FakePage:
    def __init__(
        self, body_text: str = "", url: str = "http://192.168.0.17/", html_text: str | None = None
    ) -> None:
        self.body_text = body_text
        # raw HTML source (page.locator("html").inner_html()); defaults to wrapping body_text
        self.html_text = (
            html_text if html_text is not None else f"<html><body>{body_text}</body></html>"
        )
        self.url = url
        self.missing: set[str] = set()
        self.locators: dict[str, FakeLocator] = {}
        self.goto_calls: list[str] = []
        self.waits: list[int] = []
        self.load_states: list[str] = []
        self.fail_goto = False
        self.on_submit: Callable[[], None] | None = None

    def locator(self, selector: str) -> FakeLocator:
        if selector not in self.locators:
            self.locators[selector] = FakeLocator(self, selector, missing=selector in self.missing)
        return self.locators[selector]

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        return self.body_text

    def get_by_text(self, text: str, exact: bool = False) -> FakeLocator:
        return FakeLocator(self, f"text={text}", missing=text not in self.body_text)

    def wait_for_url(self, pattern: str, timeout: int | None = None) -> None:
        if "dashboard" not in self.url:
            raise PlaywrightTimeoutError("url timeout")

    def wait_for_load_state(self, state: str, timeout: int | None = None) -> None:
        self.load_states.append(state)

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)

    def goto(self, url: str, **kwargs: Any) -> None:
        if self.fail_goto:
            raise PlaywrightError("nav failed")
        self.goto_calls.append(url)
        self.url = url


class FakeContext:
    def __init__(self) -> None:
        self.cleared: list[str | None] = []

    def clear_cookies(self, domain: str | None = None) -> None:
        self.cleared.append(domain)


@pytest.fixture(autouse=True)
def _no_human_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("pagerunner.executor.steps.login.human_pause", lambda rng: None)


@pytest.fixture
def cred_store(tmp_path: Path) -> CredentialStore:
    store = CredentialStore(tmp_path / "credentials.enc")
    store.set("switch_17", "admin", "s3cret")
    return store


def _auth(**overrides: Any) -> AuthStep:
    raw: dict[str, Any] = {
        "credential_ref": "switch_17",
        "password_selector": "input[name=password]",
        "submit_selector": "#go",
        "success_url_contains": "dashboard",
    }
    raw.update(overrides)
    return AuthStep.model_validate(raw)


def _browse_job(auth: AuthStep) -> Job:
    return Job.model_validate(
        {
            "job_id": "lan-1",
            "type": "browse",
            "url": "http://192.168.0.17/",
            "auth": auth.model_dump(exclude_none=True),
            "steps": [{"action": "screenshot"}],
        }
    )


def test_password_only_login_fills_no_username(cred_store: CredentialStore) -> None:
    page = FakePage()
    page.on_submit = lambda: setattr(page, "url", "http://192.168.0.17/dashboard")
    run_login(page, _auth(), cred_store, random.Random(1), 30)  # type: ignore[arg-type]
    assert page.locator("input[name=password]").value == "s3cret"
    # B-52: without username_selector no username field is even looked up
    assert set(page.locators) == {"input[name=password]", "#go"}
    assert page.load_states == ["networkidle"]  # B-53 settle ran


def test_login_with_username_fills_both(cred_store: CredentialStore) -> None:
    page = FakePage()
    page.on_submit = lambda: setattr(page, "url", "http://192.168.0.17/dashboard")
    run_login(page, _auth(username_selector="#u"), cred_store, random.Random(1), 30)  # type: ignore[arg-type]
    assert page.locator("#u").value == "admin"
    assert page.locator("input[name=password]").value == "s3cret"


def test_login_selector_missing_reports_session_blocked(cred_store: CredentialStore) -> None:
    # faithful to the 2026-11-28 incident page: the marker sits inside a <script> tag,
    # so visible text (inner_text) is empty — detection must also scan the raw HTML
    page = FakePage(
        body_text="",
        html_text='<html><body><script type="text/javascript">alert("If a user is logged '
        'in already, other users will not be able to access the webpage.");</script></body></html>',
    )
    page.missing.add("input[name=password]")
    with pytest.raises(SessionBlocked) as exc_info:
        run_login(page, _auth(), cred_store, random.Random(1), 30)  # type: ignore[arg-type]
    assert exc_info.value.taxonomy == "session_blocked"
    assert exc_info.value.details["marker"] == "logged in already"
    assert exc_info.value.details["selector"] == "input[name=password]"


def test_session_blocked_marker_in_visible_text(cred_store: CredentialStore) -> None:
    page = FakePage(body_text="Another user is logged in on this device.")
    page.missing.add("input[name=password]")
    with pytest.raises(SessionBlocked, match="active session"):
        run_login(page, _auth(), cred_store, random.Random(1), 30)  # type: ignore[arg-type]


def test_login_selector_missing_without_marker_stays_selector_not_found(
    cred_store: CredentialStore,
) -> None:
    page = FakePage(body_text="ordinary login page")
    page.missing.add("input[name=password]")
    with pytest.raises(SelectorNotFound, match="login selector not found"):
        run_login(page, _auth(), cred_store, random.Random(1), 30)  # type: ignore[arg-type]


def test_success_any_change_accepts_changed_page(cred_store: CredentialStore) -> None:
    page = FakePage()

    def _after_submit() -> None:
        page.url = "http://192.168.0.17/index.htm"
        page.body_text = "SmartLite G1080 dashboard"

    page.on_submit = _after_submit
    auth = _auth(success_url_contains=None, success_any_change=True)
    run_login(page, auth, cred_store, random.Random(1), 30)  # type: ignore[arg-type]
    # must not raise


def test_success_any_change_fails_when_page_unchanged(cred_store: CredentialStore) -> None:
    page = FakePage()
    auth = _auth(success_url_contains=None, success_any_change=True)
    with pytest.raises(LoginFailed, match="did not change"):
        run_login(page, auth, cred_store, random.Random(1), 1)  # type: ignore[arg-type]


def test_release_logout_url_success(cred_store: CredentialStore) -> None:
    page = FakePage()
    job = _browse_job(_auth(logout_url="/logoff.htm"))
    outcome = release_device_session(page, FakeContext(), job)  # type: ignore[arg-type]
    assert outcome == "true"
    assert page.goto_calls == ["http://192.168.0.17/logoff.htm"]


def test_release_logout_url_failure_reports_false(cred_store: CredentialStore) -> None:
    page = FakePage()
    page.fail_goto = True
    job = _browse_job(_auth(logout_url="/logoff.htm"))
    assert release_device_session(page, FakeContext(), job) == "false"  # type: ignore[arg-type]


def test_release_logout_selector_clicks(cred_store: CredentialStore) -> None:
    page = FakePage()
    job = _browse_job(_auth(success_url_contains="dashboard", logout_selector="#out"))
    assert release_device_session(page, FakeContext(), job) == "true"  # type: ignore[arg-type]
    assert page.locator("#out").clicked


def test_release_isolate_session_clears_host_cookies(cred_store: CredentialStore) -> None:
    page = FakePage()
    ctx = FakeContext()
    job = _browse_job(_auth(isolate_session=True))
    assert release_device_session(page, ctx, job) == "true"  # type: ignore[arg-type]
    assert ctx.cleared == ["192.168.0.17", ".192.168.0.17"]


def test_release_without_config_is_unknown(cred_store: CredentialStore) -> None:
    page = FakePage()
    job = _browse_job(_auth())
    assert release_device_session(page, FakeContext(), job) == "unknown"  # type: ignore[arg-type]


def test_extract_retries_once_when_text_empty() -> None:
    class _Page(FakePage):
        reads = 0

        def inner_text(self, selector: str, timeout: int | None = None) -> str:
            self.reads += 1
            return "" if self.reads == 1 else "SmartLite G1080"

    page = _Page()
    step = BrowseStep.model_validate({"action": "extract", "what": "text"})
    job = _browse_job(_auth())
    extracts: list[dict[str, Any]] = []
    _extract(page, step, job, 1, extracts, None)  # type: ignore[arg-type]
    assert page.reads == 2
    assert page.waits == [1500]
    assert extracts[0]["chars"] == len("SmartLite G1080")
    assert extracts[0]["full_chars"] == len("SmartLite G1080")

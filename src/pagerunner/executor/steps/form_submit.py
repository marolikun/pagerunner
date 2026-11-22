from __future__ import annotations

import contextlib
import random
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import (
    BotDetection,
    NetworkFailure,
    PageStructureChanged,
    RunnerError,
    RunnerTimeout,
    SelectorNotFound,
    StageBRequired,
)
from ...models.job import CaptchaStep, FormField, Job
from ...session.credentials import CredentialStore
from ...session.profile import ProfileStore
from ..human import human_pause, humanize_motion
from .login import run_login

_FIELD_WAIT_S = 15.0
_COOKIE_BANNER_WAIT_S = 5.0

# Built-in accept-all candidates: common CMPs (OneTrust, Usercentrics, Cookiebot, Didomi,
# TrustArc, Quantcast, Sourcepoint), German/English accept-all button texts, AND
# paywall/consent overlays on news sites ("Weiter mit Werbung" vs. Abo — the free path is
# the accept-equivalent there). Matched as one combined locator across frames, first visible
# wins. Best-effort: never fails the job when absent.
_ACCEPT_ALL_SELECTORS = (
    "#onetrust-accept-btn-handler",
    "button[data-testid='uc-accept-all-button']",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "#didomi-notice-agree-button",
    "button[aria-label*='accept all' i]",
    "button:has-text('Alle akzeptieren')",
    "button:has-text('Alle zulassen')",
    "button:has-text('Accept all')",
    "button:has-text('Agree to all')",
    "a:has-text('Alle akzeptieren')",
    "a:has-text('Accept all')",
    "button:has-text('Zustimmen')",
    "button:has-text('Einverstanden')",
    "button:has-text('Weiter mit Werbung')",
    "a:has-text('Weiter mit Werbung')",
    "[role='button']:has-text('Weiter mit Werbung')",
    "button:has-text('Mit Werbung fortfahren')",
    "a:has-text('Mit Werbung fortfahren')",
    "button:has-text('Weiter ohne Abo')",
    "a:has-text('Weiter ohne Abo')",
    "button:has-text('Akzeptieren und weiter')",
    "a:has-text('Akzeptieren und weiter')",
    "button:has-text('Continue with ads')",
    "a:has-text('Continue with ads')",
    "button:has-text('Continue for free')",
    "button:has-text('Accept and continue')",
)
_CAPTCHA_WAIT_S = 10.0
_CHALLENGE_WAIT_S = 8.0


def run_form_submit(
    page: Page,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    credentials: CredentialStore | None = None,
) -> None:
    """Navigate → optional login (C2) → cookie banner → fields → captcha → submit → verify."""
    _navigate(page, job)
    if job.auth is not None:
        if credentials is None:
            raise RunnerError("internal error: auth job without credential store")
        run_login(page, job.auth, credentials, rng, job.timeout_s)
    humanize_motion(page, rng)
    _accept_cookies(page, job, rng)
    for form_field in job.fields:
        _fill_field(page, form_field, store, rng, job.timeout_s)
    if job.captcha is not None and not _solve_captcha(page, job.captcha, rng):
        raise StageBRequired("captcha gate present but not solvable automatically")
    humanize_motion(page, rng)
    if job.submit_selector is not None:
        _submit(page, job.submit_selector, rng)
    _verify_success(page, job)


def _navigate(page: Page, job: Job) -> None:
    timeout_ms = job.timeout_s * 1000
    try:
        response = page.goto(str(job.url), wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise RunnerTimeout(f"navigation to {job.url} timed out") from exc
    except PlaywrightError as exc:
        raise NetworkFailure(f"navigation to {job.url} failed: {exc}") from exc
    if response is not None and response.status == 403:
        raise BotDetection("HTTP 403 on navigation — possible bot detection")
    if response is not None and response.status >= 400:
        raise NetworkFailure(f"HTTP {response.status} on navigation to {job.url}")


def _accept_cookies(page: Page, job: Job, rng: random.Random) -> None:
    """Click an accept-all cookie button, searching the main frame AND all child frames
    (many CMPs render the banner inside an iframe, which page.locator does not cross).
    Best-effort with one shared time budget: no banner anywhere -> silent return."""
    selectors: tuple[str, ...]
    if job.cookie_banner_selector:
        selectors = (job.cookie_banner_selector,)
    elif job.accept_cookies:
        selectors = _ACCEPT_ALL_SELECTORS
    else:
        return
    combined = ", ".join(selectors)
    deadline = time.monotonic() + _COOKIE_BANNER_WAIT_S
    for frame in page.frames:
        remaining_ms = int(max(0.0, deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return
        locator = frame.locator(combined).first
        try:
            locator.wait_for(state="visible", timeout=remaining_ms)
        except PlaywrightTimeoutError:
            continue
        with contextlib.suppress(PlaywrightError):
            locator.click()
        human_pause(rng)
        return


def _fill_field(
    page: Page,
    field: FormField,
    store: ProfileStore,
    rng: random.Random,
    timeout_s: int,
) -> None:
    locator = page.locator(field.selector)
    try:
        locator.wait_for(state="visible", timeout=min(timeout_s, _FIELD_WAIT_S) * 1000)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"field selector not found: {field.selector}") from exc
    value = store.get(field.value_ref)
    human_pause(rng)
    if field.action == "check":
        locator.check()
    else:
        locator.click()
        for char in value:
            locator.press(char)
            time.sleep(rng.uniform(0.02, 0.12))
    human_pause(rng)
    actual = locator.input_value()
    if actual != value:
        raise PageStructureChanged(
            f"field verification failed for selector {field.selector}",
            details={"expected_length": len(value), "actual_length": len(actual)},
        )


def _solve_captcha(page: Page, captcha: CaptchaStep, rng: random.Random) -> bool:
    box = page.locator(captcha.selector)
    try:
        box.wait_for(state="visible", timeout=_CAPTCHA_WAIT_S * 1000)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"captcha selector not found: {captcha.selector}") from exc
    box.click()
    human_pause(rng)
    if captcha.challenge_selector:
        try:
            page.locator(captcha.challenge_selector).wait_for(
                state="visible", timeout=_CHALLENGE_WAIT_S * 1000
            )
            return False
        except PlaywrightTimeoutError:
            pass
    return True


def _submit(page: Page, submit_selector: str, rng: random.Random) -> None:
    submit = page.locator(submit_selector)
    try:
        submit.wait_for(state="visible", timeout=_FIELD_WAIT_S * 1000)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"submit selector not found: {submit_selector}") from exc
    submit.click()
    human_pause(rng)


def _verify_success(page: Page, job: Job) -> None:
    timeout_ms = job.timeout_s * 1000
    if job.success_url_contains:
        try:
            page.wait_for_url(f"**/*{job.success_url_contains}*", timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            raise RunnerTimeout(
                f"final URL did not contain {job.success_url_contains!r} within {job.timeout_s}s"
            ) from exc
    if job.success_text:
        try:
            page.get_by_text(job.success_text, exact=False).first.wait_for(
                state="visible", timeout=timeout_ms
            )
        except PlaywrightTimeoutError as exc:
            raise RunnerTimeout(
                f"success text {job.success_text!r} not visible within {job.timeout_s}s"
            ) from exc

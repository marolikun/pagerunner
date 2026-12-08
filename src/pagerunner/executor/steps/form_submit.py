from __future__ import annotations

import contextlib
import logging
import random
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import (
    AlreadySubmitted,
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
from ...session.site_profiles import SiteProfileStore
from ..botwalls import BotWallLibrary, check_bot_wall
from ..human import human_pause, humanize_motion
from ..overlays import (
    BUILTIN_ACCEPT_ALL_SELECTORS,
    OverlayLibrary,
    text_selector_from_element,
)
from .login import _page_fingerprint, run_login

logger = logging.getLogger("pagerunner")

_FIELD_WAIT_S = 15.0
_COOKIE_BANNER_WAIT_S = 5.0

# Built-in accept-all candidates (BUILTIN_ACCEPT_ALL_SELECTORS) live in executor/overlays.py
# and are extended at runtime by the overlay selector library (repo data/overlay_selectors.txt
# + the learned file on the Pi). Alias kept for backward compatibility.
_ACCEPT_ALL_SELECTORS = BUILTIN_ACCEPT_ALL_SELECTORS
# Appended to every overlay selector as an alternative: web components (custom elements)
# often render a zero-size host with the real button inside the shadow root — Playwright's
# css engine pierces open shadow roots, so "<host> :is(button, ...)" finds the inner button.
_SHADOW_PIERCE_SUFFIX = " :is(button, a, [role='button'], [class*='button'], [class*='btn'])"
_CAPTCHA_WAIT_S = 10.0
_CHALLENGE_WAIT_S = 8.0


def run_form_submit(
    page: Page,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    credentials: CredentialStore | None = None,
    library: OverlayLibrary | None = None,
    site_profiles: SiteProfileStore | None = None,
    botwalls: BotWallLibrary | None = None,
) -> None:
    """Navigate → optional login (C2) → cookie banner → fields → captcha → submit → verify."""
    _navigate(page, job, botwalls=botwalls)
    if job.auth is not None:
        if credentials is None:
            raise RunnerError("internal error: auth job without credential store")
        run_login(page, job.auth, credentials, rng, job.timeout_s)
        check_bot_wall(page, botwalls, context="after login")  # B-36
    humanize_motion(page, rng)
    _accept_cookies(page, job, rng, library=library)
    check_bot_wall(page, botwalls, context="after cookie banner")  # B-36
    host = urlsplit(str(job.url)).hostname
    for form_field in job.fields:
        _fill_field(
            page,
            form_field,
            store,
            rng,
            job.timeout_s,
            job=job,
            host=host,
            site_profiles=site_profiles,
        )
    if job.captcha is not None and not _solve_captcha(page, job.captcha, rng):
        raise StageBRequired("captcha gate present but not solvable automatically")
    humanize_motion(page, rng)
    if job.skip_if_text_visible:
        _check_not_already_submitted(page, job.skip_if_text_visible)
    before = _page_fingerprint(page) if job.success_any_change else None
    if job.submit_selector is not None:
        _submit(page, job.submit_selector, rng)
    check_bot_wall(page, botwalls, context="after submit")  # B-36
    _verify_success(page, job, before)


def _navigate(page: Page, job: Job, *, botwalls: BotWallLibrary | None = None) -> None:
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
    check_bot_wall(page, botwalls, context=f"navigation to {job.url}")  # B-36


def _accept_cookies(
    page: Page,
    job: Job,
    rng: random.Random,
    library: OverlayLibrary | None = None,
) -> None:
    """Click an accept-all cookie/overlay button, searching the main frame AND all child
    frames (many CMPs render the banner inside an iframe, which page.locator does not cross).
    Selectors come from the overlay library (built-ins + repo file + learned file on the Pi)
    unless the job sets an explicit cookie_banner_selector, which always wins. Each selector
    is also tried in a shadow-piercing variant (for web-component hosts whose real button
    lives inside the shadow root, e.g. rp-online.de's <custom-button id="consentAccept">).
    Best-effort with one shared time budget: no banner anywhere -> silent return.
    A successful click is reported back to the library so it can learn the selector."""
    selectors: tuple[str, ...]
    if job.cookie_banner_selector:
        selectors = (job.cookie_banner_selector,)
    elif job.accept_cookies:
        selectors = library.selectors() if library is not None else _ACCEPT_ALL_SELECTORS
    else:
        return
    combined = ", ".join(
        [*selectors, *(selector + _SHADOW_PIERCE_SUFFIX for selector in selectors)]
    )
    deadline = time.monotonic() + _COOKIE_BANNER_WAIT_S
    for frame in page.frames:
        remaining_ms = int(max(0.0, deadline - time.monotonic()) * 1000)
        if remaining_ms <= 0:
            return
        # filter(visible=True) is essential: .first alone would pick a zero-size web-component
        # host (attached but invisible) that appears earlier in DOM order than the real,
        # visible button inside its shadow root.
        locator = frame.locator(combined).filter(visible=True).first
        try:
            locator.wait_for(state="visible", timeout=remaining_ms)
        except PlaywrightTimeoutError:
            continue
        clicked = False
        with contextlib.suppress(PlaywrightError):
            locator.click()
            clicked = True
        if clicked:
            logger.info("overlay/cookie banner clicked in frame %r", getattr(frame, "name", ""))
            if library is not None:
                _learn_clicked(locator, job, library)
        human_pause(rng)
        return


def _learn_clicked(locator: Locator, job: Job, library: OverlayLibrary) -> None:
    """Persist what worked so future jobs remember it (self-learning library):
    an explicit per-job cookie_banner_selector always, plus a text-based selector
    derived from the clicked element itself (e.g. button:has-text('Akzeptieren und weiter')).
    Best-effort: never raises."""
    if job.cookie_banner_selector:
        library.learn(job.cookie_banner_selector)
    info: object = None
    with contextlib.suppress(Exception):
        info = locator.evaluate(
            "el => ({tag: el.tagName ? el.tagName.toLowerCase() : '',"
            " text: (el.innerText || el.textContent || '').trim()})"
        )
    if isinstance(info, dict):
        derived = text_selector_from_element(info.get("tag"), info.get("text"))
        if derived is not None:
            library.learn(derived)


def _fill_field(
    page: Page,
    field: FormField,
    store: ProfileStore,
    rng: random.Random,
    timeout_s: int,
    *,
    job: Job | None = None,
    host: str | None = None,
    site_profiles: SiteProfileStore | None = None,
    frame: Frame | None = None,
) -> None:
    # B-57: with a frame target the field lives in that frame, not the main frame
    locator = (frame if frame is not None else page).locator(field.selector)
    try:
        locator.wait_for(state="visible", timeout=min(timeout_s, _FIELD_WAIT_S) * 1000)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"field selector not found: {field.selector}") from exc
    if field.action == "radio":
        # B-20: radio takes no value_ref — the selector picks the input; verify it got checked
        human_pause(rng)
        locator.click()
        human_pause(rng)
        if not locator.is_checked():
            raise PageStructureChanged(f"radio verification failed for selector {field.selector}")
        return
    value_ref = field.value_ref
    if value_ref is None:  # only radio may omit it (model-enforced)
        raise RunnerError(f"internal error: action {field.action!r} without value_ref")
    value = store.get_resolved(
        value_ref,
        profile=job.profile if job is not None else None,
        host=host,
        site_profiles=site_profiles,
    )
    human_pause(rng)
    if field.action == "check":
        locator.check()
        if not locator.is_checked():
            raise PageStructureChanged(f"check verification failed for selector {field.selector}")
    elif field.action == "select":
        _select_option(locator, value, field.selector)
    elif field.action == "date":
        locator.fill(value)  # input[type=date] expects YYYY-MM-DD
    else:  # fill: type like a human
        locator.click()
        for char in value:
            locator.press(char)
            time.sleep(rng.uniform(0.02, 0.12))
    human_pause(rng)
    if field.action in ("fill", "date"):
        actual = locator.input_value()
        if actual != value:
            raise PageStructureChanged(
                f"field verification failed for selector {field.selector}",
                details={"expected_length": len(value), "actual_length": len(actual)},
            )


def _select_option(locator: Locator, value: str, selector: str) -> None:
    """B-20: pick a dropdown option by value, falling back to the visible label; verified."""
    try:
        locator.select_option(value)
    except PlaywrightError:
        try:
            locator.select_option(label=value)
        except PlaywrightError as exc:
            raise PageStructureChanged(
                f"select option not found for {selector}: {value!r}"
            ) from exc
    selected = locator.evaluate(
        "el => { const o = el.selectedOptions[0];"
        " return o ? {value: o.value, label: o.label} : null; }"
    )
    if not (
        isinstance(selected, dict)
        and (selected.get("value") == value or selected.get("label") == value)
    ):
        raise PageStructureChanged(
            f"select verification failed for {selector}", details={"expected": value}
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


def _check_not_already_submitted(page: Page, text: str) -> None:
    """B-62 idempotency guard: if `text` is already visible before submitting (confirmation
    of a previous attempt, e.g. after a timeout retry), abort instead of submitting again."""
    locator = page.get_by_text(text, exact=False).first
    try:
        locator.wait_for(state="visible", timeout=2000)
    except PlaywrightTimeoutError:
        return
    raise AlreadySubmitted(
        f"text {text!r} already visible before submit — form was already submitted; "
        "not submitting again"
    )


def _verify_success(page: Page, job: Job, before: tuple[str, str] | None = None) -> None:
    """B-62: success is an OR-chain over success_url_contains / success_text /
    success_any_change (URL or page fingerprint changed vs `before`), all sharing ONE
    deadline of job.timeout_s. Previously each criterion waited the full timeout
    sequentially (AND), so a wrong literal cost the full timeout and caused retry loops."""
    deadline = time.monotonic() + job.timeout_s
    while True:
        if job.success_url_contains and job.success_url_contains in page.url:
            return
        if job.success_text and page.get_by_text(job.success_text, exact=False).first.is_visible():
            return
        if job.success_any_change and before is not None and _page_fingerprint(page) != before:
            return
        if time.monotonic() >= deadline:
            criteria = [
                name
                for name, set_ in (
                    ("success_url_contains", job.success_url_contains),
                    ("success_text", job.success_text),
                    ("success_any_change", job.success_any_change),
                )
                if set_
            ]
            raise RunnerTimeout(
                f"no success criterion met within {job.timeout_s}s (tried: {', '.join(criteria)})"
            )
        page.wait_for_timeout(500)

from __future__ import annotations

import contextlib
import logging
import random
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import LoginFailed, RunnerError, SelectorNotFound, SessionBlocked
from ...models.job import AuthStep
from ...session.credentials import CredentialStore
from ..human import human_pause

logger = logging.getLogger("pagerunner.login")

_LOGIN_FIELD_WAIT_S = 30.0
# B-53: short settle after a successful login — many device UIs render the post-login
# page via JavaScript, so an extract step right after the login would read an empty page
_SETTLE_AFTER_LOGIN_S = 5.0
# B-56: text markers of an "another session is active" page (single-user device UIs, e.g.
# GoAhead-based manageable switches) — matched case-insensitively against the body text
_SESSION_BLOCKED_MARKERS = (
    "already logged in",
    "logged in already",
    "other users will not be able to access",
    "another user is logged in",
    "another session is active",
    "bereits angemeldet",
    "bereits eingeloggt",
)


def run_login(
    page: Page, auth: AuthStep, credentials: CredentialStore, rng: random.Random, timeout_s: int
) -> None:
    """Fill the login form from the local encrypted store.

    Credential values are typed like a human and are never logged or reported;
    only the credential_ref is audit-logged (B-13). B-52: when `username_selector` is
    omitted (password-only login devices), only the password field is filled.
    """
    logger.info("login step started", extra={"credential_ref": auth.credential_ref})
    ref = auth.credential_ref
    if ref is None:
        # B-49: resolve_auth_ref runs in run_job before this; None here is an internal error
        raise RunnerError("internal error: auth block without credential_ref after B-49 resolution")
    cred = credentials.get(ref)
    timeout_ms = min(timeout_s, _LOGIN_FIELD_WAIT_S) * 1000
    fields: list[tuple[Locator, str]] = []
    if auth.username_selector is not None:
        fields.append((page.locator(auth.username_selector), auth.username_selector))
    fields.append((page.locator(auth.password_selector), auth.password_selector))
    for locator, selector in fields:
        try:
            locator.wait_for(state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            marker = _active_session_marker(page)
            if marker is not None:
                # B-56: the device serves a "session already active" page instead of the
                # login form — its own taxonomy, not a broken selector
                raise SessionBlocked(
                    f"device reports an active session instead of the login form "
                    f"(marker {marker!r}); login selector not present: {selector}",
                    details={"selector": selector, "marker": marker},
                ) from exc
            raise SelectorNotFound(f"login selector not found: {selector}") from exc
    human_pause(rng)
    if auth.username_selector is not None:
        username_field = page.locator(auth.username_selector)
        username_field.click()
        for char in cred.username:
            username_field.press(char)
            time.sleep(rng.uniform(0.02, 0.12))
        human_pause(rng)
    password_field = page.locator(auth.password_selector)
    password_field.click()
    for char in cred.password:
        password_field.press(char)
        time.sleep(rng.uniform(0.05, 0.15))
    if len(password_field.input_value()) != len(cred.password):
        raise LoginFailed("password field verification failed (length mismatch)")
    before = _page_fingerprint(page)
    submit = page.locator(auth.submit_selector)
    try:
        submit.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"login submit selector not found: {auth.submit_selector}") from exc
    submit.click()
    human_pause(rng)
    _verify_login(page, auth, timeout_s, before)
    _settle_after_login(page, timeout_s, rng)
    logger.info("login succeeded", extra={"credential_ref": auth.credential_ref})


def _active_session_marker(page: Page) -> str | None:
    """B-56: return the matched 'session already active' marker on the current page, if any.

    Matched against visible text AND the raw HTML source: single-user device UIs (e.g.
    GoAhead-based switches) deliver the message inside a <script>alert(...)</script> tag,
    which inner_text does not see — that is exactly the page from the 2026-11-28 incident.
    """
    candidates: list[str] = []
    with contextlib.suppress(PlaywrightError):
        candidates.append(page.inner_text("body", timeout=3000).lower())
    with contextlib.suppress(PlaywrightError):
        candidates.append(page.locator("html").inner_html(timeout=3000).lower())
    for text in candidates:
        for marker in _SESSION_BLOCKED_MARKERS:
            if marker in text:
                return marker
    return None


def _page_fingerprint(page: Page) -> tuple[str, str]:
    """URL + bounded body text — used by B-54 `success_any_change` to detect that the page
    changed after submit (device UIs often keep the URL unchanged)."""
    try:
        text = page.inner_text("body", timeout=3000)[:4000]
    except PlaywrightError:
        text = ""
    return page.url, text


def _verify_login(page: Page, auth: AuthStep, timeout_s: int, before: tuple[str, str]) -> None:
    timeout_ms = timeout_s * 1000
    if auth.success_any_change:
        # B-54: success = the page changed after submit (URL or content); useful for a
        # first login where the post-login page is not yet known
        if _changed_within(page, before, timeout_ms):
            return
        raise LoginFailed("login success signal not observed: page did not change after submit")
    try:
        if auth.success_url_contains:
            page.wait_for_url(f"**/*{auth.success_url_contains}*", timeout=timeout_ms)
        if auth.success_text:
            page.get_by_text(auth.success_text, exact=False).first.wait_for(
                state="visible", timeout=timeout_ms
            )
    except PlaywrightTimeoutError as exc:
        raise LoginFailed(
            "login success signal not observed (bad credentials or captcha gate)"
        ) from exc


def _changed_within(page: Page, before: tuple[str, str], timeout_ms: int) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while True:
        with contextlib.suppress(PlaywrightError):
            if _page_fingerprint(page) != before:
                return True
        if time.monotonic() >= deadline:
            return False
        page.wait_for_timeout(500)


def _settle_after_login(page: Page, timeout_s: int, rng: random.Random) -> None:
    """B-53: brief settle after a successful login so a JS-built post-login page is ready
    before the first extract step reads it. Best-effort — the steps' own waits still apply."""
    with contextlib.suppress(PlaywrightError):
        page.wait_for_load_state(
            "networkidle", timeout=min(_SETTLE_AFTER_LOGIN_S, timeout_s) * 1000
        )
    human_pause(rng)

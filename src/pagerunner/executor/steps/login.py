from __future__ import annotations

import logging
import random
import time

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import LoginFailed, RunnerError, SelectorNotFound
from ...models.job import AuthStep
from ...session.credentials import CredentialStore
from ..human import human_pause

logger = logging.getLogger("pagerunner.login")

_LOGIN_FIELD_WAIT_S = 30.0


def run_login(
    page: Page, auth: AuthStep, credentials: CredentialStore, rng: random.Random, timeout_s: int
) -> None:
    """Fill the login form from the local encrypted store.

    Credential values are typed like a human and are never logged or reported;
    only the credential_ref is audit-logged (B-13).
    """
    logger.info("login step started", extra={"credential_ref": auth.credential_ref})
    ref = auth.credential_ref
    if ref is None:
        # B-49: resolve_auth_ref runs in run_job before this; None here is an internal error
        raise RunnerError("internal error: auth block without credential_ref after B-49 resolution")
    cred = credentials.get(ref)
    timeout_ms = min(timeout_s, _LOGIN_FIELD_WAIT_S) * 1000
    username_field = page.locator(auth.username_selector)
    password_field = page.locator(auth.password_selector)
    for locator, selector in (
        (username_field, auth.username_selector),
        (password_field, auth.password_selector),
    ):
        try:
            locator.wait_for(state="visible", timeout=timeout_ms)
        except PlaywrightTimeoutError as exc:
            raise SelectorNotFound(f"login selector not found: {selector}") from exc
    human_pause(rng)
    username_field.click()
    for char in cred.username:
        username_field.press(char)
        time.sleep(rng.uniform(0.02, 0.12))
    human_pause(rng)
    password_field.click()
    for char in cred.password:
        password_field.press(char)
        time.sleep(rng.uniform(0.05, 0.15))
    if len(password_field.input_value()) != len(cred.password):
        raise LoginFailed("password field verification failed (length mismatch)")
    submit = page.locator(auth.submit_selector)
    try:
        submit.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise SelectorNotFound(f"login submit selector not found: {auth.submit_selector}") from exc
    submit.click()
    human_pause(rng)
    _verify_login(page, auth, timeout_s)
    logger.info("login succeeded", extra={"credential_ref": auth.credential_ref})


def _verify_login(page: Page, auth: AuthStep, timeout_s: int) -> None:
    timeout_ms = timeout_s * 1000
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

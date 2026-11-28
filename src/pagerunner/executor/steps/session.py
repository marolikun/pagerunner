from __future__ import annotations

import logging
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError

from ...models.job import Job

logger = logging.getLogger("pagerunner.session")

# B-51: bounded budgets for the best-effort logout — it must never hang a job (the
# watchdog path also runs it before the hard kill, so keep it short)
_LOGOUT_NAV_TIMEOUT_S = 10.0
_LOGOUT_CLICK_WAIT_S = 5.0


def release_device_session(page: Page, context: BrowserContext, job: Job) -> str:
    """B-51: release the device session after an auth job — best-effort, never raises.

    Returns "true" when the configured logout ran (and cookies were dropped, when
    `isolate_session` is set) without error, "false" when a logout was configured but
    failed, "unknown" when nothing was configured. Callers handle the dead-browser case
    (watchdog kill) by reporting "unknown" themselves.
    """
    auth = job.auth
    if auth is None:
        return "unknown"
    if not (auth.logout_url or auth.logout_selector or auth.isolate_session):
        return "unknown"
    released = True
    if auth.logout_url:
        url = urljoin(str(job.url), auth.logout_url)
        try:
            page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=min(_LOGOUT_NAV_TIMEOUT_S, job.timeout_s) * 1000,
            )
            logger.info("logout via logout_url", extra={"logout_url": url})
        except Exception as exc:
            released = False
            logger.warning("logout_url %r failed (best-effort): %s", url, exc)
    if auth.logout_selector:
        try:
            locator = page.locator(auth.logout_selector).filter(visible=True).first
            locator.wait_for(state="visible", timeout=_LOGOUT_CLICK_WAIT_S * 1000)
            locator.click(timeout=_LOGOUT_CLICK_WAIT_S * 1000)
            logger.info(
                "logout via logout_selector", extra={"logout_selector": auth.logout_selector}
            )
        except Exception as exc:
            released = False
            logger.warning("logout_selector %r failed (best-effort): %s", auth.logout_selector, exc)
    if auth.isolate_session:
        host = urlsplit(str(job.url)).hostname
        if host and not clear_host_cookies(context, host):
            released = False
    return "true" if released else "false"


def clear_host_cookies(context: BrowserContext, host: str) -> bool:
    """B-51 `isolate_session`: drop the host's cookies from the persistent profile so a
    single-user device is not blocked by leftover session cookies (domain cookies are
    stored with a leading dot, host-only ones without — cover both). Best-effort."""
    try:
        context.clear_cookies(domain=host)
        context.clear_cookies(domain=f".{host}")
        logger.info("session cookies cleared for host", extra={"host": host})
        return True
    except PlaywrightError as exc:
        logger.warning("clear_cookies(%r) failed (best-effort): %s", host, exc)
        return False

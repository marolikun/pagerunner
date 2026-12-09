from __future__ import annotations

import logging
import random
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import (
    BotDetection,
    NetworkFailure,
    PageStructureChanged,
    RunnerError,
    RunnerTimeout,
    SelectorNotFound,
)
from ...maintenance import harden_artifact_dir
from ...models.job import BrowseStep, FormField, Job
from ...session.credentials import CredentialStore
from ...session.profile import ProfileStore
from ...session.site_profiles import SiteProfileStore
from ..botwalls import BotWallLibrary, check_bot_wall
from ..human import human_pause, humanize_motion
from ..overlays import OverlayLibrary
from .form_submit import _accept_cookies, _fill_field, _navigate, _verify_success
from .login import run_login

logger = logging.getLogger("pagerunner")

# B-59 post step: default content type for CGI-style form posts; the response read-back is
# clamped like extract (B-40) and appended to the same 0600 artifact file, so the
# retention prune (B-44) covers it via the *.extract.txt pattern.
_POST_DEFAULT_CONTENT_TYPE = "application/x-www-form-urlencoded"

_STEP_WAIT_S = 15
_SCROLL_DELTA = 400
# B-40 extract step: read back page/subtree text or HTML without relying on screenshots.
_EXTRACT_DEFAULT_MAX_CHARS = 20_000
_EXTRACT_PREVIEW_CHARS = 1_500
# B-53: wait before the single re-read when a text extract comes back empty (JS-built page)
_EMPTY_EXTRACT_RETRY_WAIT_MS = 1_500


def run_browse(
    page: Page,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    credentials: CredentialStore | None = None,
    library: OverlayLibrary | None = None,
    site_profiles: SiteProfileStore | None = None,
    extracts: list[dict[str, Any]] | None = None,
    artifact_dir: Path | None = None,
    botwalls: BotWallLibrary | None = None,
) -> None:
    """browse job (B-37): navigate -> optional login (C2) -> cookie banner -> verified steps.

    The runner captures the evidence screenshot after this returns (success or failure),
    so an explicit "screenshot" step is an accepted no-op marker. B-40 "extract" steps
    append read-back records to ``extracts`` (full clamped text goes to the artifact file
    under ``artifact_dir`` when given).

    B-36: after navigation/login/cookie banner and after EVERY step the page is scanned
    for bot walls / captcha frames — a wall appearing mid-flow (e.g. after a submit or
    goto step) aborts with `bot_detection`/`captcha_unsolvable` instead of a confusing
    selector_not_found on the challenge page.
    """
    _navigate(page, job, botwalls=botwalls)
    if job.auth is not None:
        if credentials is None:
            raise RunnerError("internal error: auth job without credential store")
        run_login(page, job.auth, credentials, rng, job.timeout_s)
        check_bot_wall(page, botwalls, context="after login")
    humanize_motion(page, rng)
    _accept_cookies(page, job, rng, library=library)
    check_bot_wall(page, botwalls, context="after cookie banner")
    host = urlsplit(str(job.url)).hostname
    for index, step in enumerate(job.steps, start=1):
        _t0 = time.monotonic()
        _run_step(
            page,
            step,
            job,
            store,
            rng,
            index,
            host=host,
            site_profiles=site_profiles,
            extracts=extracts,
            artifact_dir=artifact_dir,
        )
        logger.info(
            "browse step %d/%d %s done in %.1fs",
            index,
            len(job.steps),
            step.action,
            time.monotonic() - _t0,
        )
        human_pause(rng)
        check_bot_wall(page, botwalls, context=f"after step {index} ({step.action})")
    humanize_motion(page, rng)
    check_bot_wall(page, botwalls, context="before success verification")
    if job.success_text or job.success_url_contains:
        logger.info("browse: verifying success criteria (timeout_s=%s)", job.timeout_s)
        _verify_success(page, job)
        logger.info("browse: success criteria met")


def _step_timeout_ms(step: BrowseStep, job: Job) -> int:
    return (step.timeout_s or min(job.timeout_s, _STEP_WAIT_S)) * 1000


def _resolve_frame(page: Page, spec: str) -> Frame:
    """B-57 (F-08): resolve a frame spec — numeric index ("0", "1", …), frame name, or a
    substring of the frame URL. Device UIs built as framesets (e.g. manageable switches)
    keep menu/content/actions in different frames; steps target them via `step.frame`."""
    frames = page.frames
    if spec.isdigit():
        index = int(spec)
        if 0 <= index < len(frames):
            return frames[index]
    for frame in frames:
        if frame.name == spec:
            return frame
    for frame in frames:
        if spec in (frame.url or ""):
            return frame
    listing = [(f.name, f.url) for f in frames]
    raise SelectorNotFound(f"frame not found: {spec!r} (available frames: {listing})")


def _step_frame(page: Page, step: BrowseStep) -> Frame | None:
    """B-57: the step's target frame, or None for the main frame."""
    if step.frame is None:
        return None
    return _resolve_frame(page, step.frame)


def _required(step: BrowseStep, field: str) -> str:
    value: str | None = getattr(step, field)
    if value is None:  # guaranteed present by BrowseStep validation
        raise RunnerError(f"internal error: step {step.action!r} without {field!r}")
    return value


def _wait_visible(page: Page, step: BrowseStep, job: Job, frame: Frame | None = None) -> Locator:
    selector = _required(step, "selector")
    # B-41: resolve to the first *visible* match — a strict-mode multi-match must not fail
    # the step ("Anmelden" can match several nodes); zero visible matches -> SelectorNotFound
    # B-57: with step.frame set, the locator lives in that frame, not the main frame
    source = frame if frame is not None else page
    locator = source.locator(selector).filter(visible=True).first
    try:
        locator.wait_for(state="visible", timeout=_step_timeout_ms(step, job))
    except PlaywrightTimeoutError as exc:
        target = f"frame {step.frame!r}" if step.frame else "main frame"
        raise SelectorNotFound(
            f"step {step.action}: selector not found in {target}: {selector}"
        ) from exc
    return locator


def _goto(page: Page, step: BrowseStep, job: Job) -> None:
    # relative goto URLs resolve against the current page
    url = urljoin(page.url, _required(step, "url"))
    timeout_ms = (step.timeout_s or job.timeout_s) * 1000
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
    except PlaywrightTimeoutError as exc:
        raise RunnerTimeout(f"goto {url} timed out") from exc
    except PlaywrightError as exc:
        raise NetworkFailure(f"goto {url} failed: {exc}") from exc
    if response is not None and response.status == 403:
        raise BotDetection("HTTP 403 on goto — possible bot detection")
    if response is not None and response.status >= 400:
        raise NetworkFailure(f"HTTP {response.status} on goto {url}")


def _extract(
    page: Page,
    step: BrowseStep,
    job: Job,
    index: int,
    extracts: list[dict[str, Any]],
    artifact_dir: Path | None,
    frame: Frame | None = None,
) -> None:
    """B-40: read back page (or subtree, when step.selector is set) text/HTML.

    B-57: with step.frame set, the read happens inside that frame; step.offset starts the
    read at a character offset (the preview stays capped, the artifact file on the Pi
    carries the full clamped text). The full clamped content is appended to
    ``<artifact_dir>/<job_id>.extract.txt`` on the Pi (SFTP-able, like screenshots); the
    result record carries only a short preview, so the cloud queue/chat stay small.
    """
    what = step.what or "text"
    max_chars = step.max_chars or _EXTRACT_DEFAULT_MAX_CHARS
    offset = step.offset or 0
    # every DOM read gets the step timeout: a hanging read (e.g. inner_html on a form with
    # embedded iframes, seen live on signin.auth.welt.de 2026-11-27) must fail fast with a
    # clear taxonomy instead of hanging until the watchdog kills the browser (B-42)
    timeout_ms = _step_timeout_ms(step, job)

    def _read() -> str:
        if step.selector:
            locator = _wait_visible(page, step, job, frame)
            return (
                locator.inner_text(timeout=timeout_ms)
                if what == "text"
                else locator.inner_html(timeout=timeout_ms)
            )
        # Page.inner_text needs a selector in Playwright's API — "body" = whole visible
        # text; Page.content() has no timeout param, so whole-page html reads via the
        # <html> element locator, which supports one. B-57: same inside a target frame.
        source = frame if frame is not None else page
        return (
            source.inner_text("body", timeout=timeout_ms)
            if what == "text"
            else source.locator("html").inner_html(timeout=timeout_ms)
        )

    try:
        content = _read()
        # B-53: an empty text read right after a login usually means the device is still
        # building its page via JavaScript — wait briefly and re-read once before giving up
        if what == "text" and not content.strip():
            page.wait_for_timeout(_EMPTY_EXTRACT_RETRY_WAIT_MS)
            content = _read()
    except PlaywrightTimeoutError as exc:
        where = f"selector {step.selector!r}" if step.selector else "whole page"
        if step.frame:
            where = f"frame {step.frame!r}, {where}"
        raise PageStructureChanged(f"extract {what!r} timed out on {where}") from exc
    full_chars = len(content)
    content = content[offset : offset + max_chars]
    path: str | None = None
    if artifact_dir is not None:
        harden_artifact_dir(artifact_dir)  # B-66: mkdir + 0700
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", job.job_id)
        file_path = artifact_dir / f"{safe_id}.extract.txt"
        with file_path.open("a", encoding="utf-8") as fh:
            header = f"--- step {index} what={what} offset={offset}"
            fh.write(f"{header} chars={len(content)}/{full_chars} ---\n")
            fh.write(content + "\n")
        # page text/HTML can contain sensitive content (e.g. router config after a C2
        # login) — keep the artifact owner-only, like the vault (values.json 0600)
        file_path.chmod(0o600)
        path = str(file_path)
    extracts.append(
        {
            "step": index,
            "what": what,
            "selector": step.selector,
            "frame": step.frame,
            "offset": offset,
            "chars": len(content),
            "full_chars": full_chars,
            "truncated": offset + len(content) < full_chars,
            "path": path,
            "preview": content[:_EXTRACT_PREVIEW_CHARS],
        }
    )


def _post(
    page: Page,
    step: BrowseStep,
    job: Job,
    index: int,
    extracts: list[dict[str, Any]],
    artifact_dir: Path | None,
) -> None:
    """B-59: raw request step for CGI device UIs (e.g. ``port_set.cgi?g_port_state=0xEF``).

    The request goes through the browser context's APIRequestContext, so the session
    cookie of the (optional) auth login rides along — no credential is ever embedded in
    the job (the body is a literal string; value_ref is rejected by the model). Policy:
    the step URL gets the same stage-C1/plain-http guards as a goto step (validator), and
    the bot-wall scan after EVERY step (B-36) still applies — never loop against a wall.

    Verification: ``expect_status`` (exact match) or, when unset, any 2xx/3xx is accepted;
    ``expect_text`` must appear in the response body. The response is recorded like an
    extract read-back (full body appended to <artifact_dir>/<job_id>.extract.txt, 0600;
    the result carries only status/chars/preview, and the URL is reported WITHOUT its
    query string so form parameters never leak into the cloud result).
    """
    url = urljoin(page.url, _required(step, "url"))
    method = step.method or "POST"
    headers = {"Content-Type": step.content_type or _POST_DEFAULT_CONTENT_TYPE}
    timeout_ms = _step_timeout_ms(step, job)
    try:
        response = page.context.request.fetch(
            url, method=method, headers=headers, data=step.body, timeout=timeout_ms
        )
    except PlaywrightError as exc:
        raise NetworkFailure(f"step post: request to {url} failed: {exc}") from exc
    try:
        response_text = response.text()
    except PlaywrightError as exc:
        raise NetworkFailure(f"step post: cannot read response body of {url}: {exc}") from exc
    status = response.status
    if step.expect_status is not None:
        if status != step.expect_status:
            raise PageStructureChanged(
                f"step post {method} {url}: expected HTTP {step.expect_status}, got {status}"
            )
    elif not 200 <= status < 400:
        raise NetworkFailure(f"step post {method} {url}: HTTP {status}")
    if step.expect_text is not None and step.expect_text not in response_text:
        raise PageStructureChanged(
            f"step post {method} {url}: response body does not contain expected text "
            f"{step.expect_text!r}"
        )
    # read-back record (same shape as extract); URL without query string (B-59 anti-leak)
    parts = urlsplit(url)
    reported_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", parts.fragment))
    max_chars = step.max_chars or _EXTRACT_DEFAULT_MAX_CHARS
    content = response_text[:max_chars]
    path: str | None = None
    if artifact_dir is not None:
        harden_artifact_dir(artifact_dir)  # B-66: mkdir + 0700
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", job.job_id)
        file_path = artifact_dir / f"{safe_id}.extract.txt"
        with file_path.open("a", encoding="utf-8") as fh:
            fh.write(
                f"--- step {index} post {method} {reported_url} status={status} "
                f"chars={len(content)}/{len(response_text)} ---\n"
            )
            fh.write(content + "\n")
        file_path.chmod(0o600)
        path = str(file_path)
    extracts.append(
        {
            "step": index,
            "what": "post",
            "method": method,
            "url": reported_url,
            "status": status,
            "chars": len(content),
            "full_chars": len(response_text),
            "truncated": len(content) < len(response_text),
            "path": path,
            "preview": content[:_EXTRACT_PREVIEW_CHARS],
        }
    )


def _run_step(
    page: Page,
    step: BrowseStep,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    index: int,
    *,
    host: str | None = None,
    site_profiles: SiteProfileStore | None = None,
    extracts: list[dict[str, Any]] | None = None,
    artifact_dir: Path | None = None,
) -> None:
    logger.info("browse step %d/%d: %s", index, len(job.steps), step.action)
    frame = _step_frame(page, step)  # B-57: resolve the target frame once per step
    if step.action == "extract":
        if extracts is None:
            raise RunnerError("internal error: extract step without extracts sink")
        _extract(page, step, job, index, extracts, artifact_dir, frame=frame)
    elif step.action == "post":
        if extracts is None:
            raise RunnerError("internal error: post step without extracts sink")
        _post(page, step, job, index, extracts, artifact_dir)
    elif step.action == "goto":
        _goto(page, step, job)
    elif step.action == "click":
        locator = _wait_visible(page, step, job, frame)
        try:
            # B-41: explicit actionability timeout — an overlay-covered element fails fast
            # with a clear taxonomy instead of hanging/generic error until the watchdog
            locator.click(timeout=_step_timeout_ms(step, job))
        except PlaywrightTimeoutError as exc:
            raise PageStructureChanged(
                f"step click: element not actionable (overlay/disabled?): {step.selector}"
            ) from exc
    elif step.action == "check":
        locator = _wait_visible(page, step, job, frame)
        try:
            locator.check(timeout=_step_timeout_ms(step, job))
        except PlaywrightTimeoutError as exc:
            raise PageStructureChanged(
                f"step check: element not actionable (overlay/disabled?): {step.selector}"
            ) from exc
        if not locator.is_checked():
            raise PageStructureChanged(f"check verification failed for selector {step.selector}")
    elif step.action == "fill":
        _fill_field(
            page,
            FormField(
                selector=_required(step, "selector"),
                value_ref=_required(step, "value_ref"),
                action="fill",
            ),
            store,
            rng,
            step.timeout_s or job.timeout_s,
            job=job,
            host=host,
            site_profiles=site_profiles,
            frame=frame,
        )
    elif step.action == "wait_for_selector":
        _wait_visible(page, step, job, frame)
    elif step.action == "wait_for_text":
        text = _required(step, "text")
        source = frame if frame is not None else page
        try:
            source.get_by_text(text, exact=False).first.wait_for(
                state="visible", timeout=_step_timeout_ms(step, job)
            )
        except PlaywrightTimeoutError as exc:
            raise PageStructureChanged(f"text not found: {text!r}") from exc
    elif step.action == "scroll":
        if step.selector:
            _wait_visible(page, step, job, frame).scroll_into_view_if_needed()
        else:
            page.mouse.wheel(0, _SCROLL_DELTA)
    elif step.action == "screenshot":
        logger.info("browse screenshot step: evidence screenshot is captured by the runner")
    elif step.action == "press":
        page.keyboard.press(_required(step, "key"))

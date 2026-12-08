from __future__ import annotations

import contextlib
import logging
import os
import random
import re
import shutil
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, ViewportSize

from .config import Settings
from .errors import RunnerError, RunnerTimeout
from .executor.botwalls import BotWallLibrary
from .executor.browser import BrowserSession
from .executor.overlays import OverlayLibrary
from .executor.steps.browse import run_browse
from .executor.steps.form_submit import run_form_submit
from .executor.steps.monitor import run_monitor
from .executor.steps.screenshot import run_screenshot
from .executor.steps.session import release_device_session
from .inbound.validator import enforce_ref_host_scoping, resolve_auth_ref, validate_job
from .maintenance import harden_artifact_dir
from .models.job import Job
from .models.result import ErrorPayload, Result
from .session.credentials import CredentialStore
from .session.profile import ProfileStore
from .session.site_credentials import SiteCredentialStore
from .session.site_profiles import SiteProfileStore
from .session.state import ProcessedJobs

_RETRYABLE_TAXONOMIES = frozenset({"timeout", "network_error"})
_STAGE_B_TAXONOMIES = frozenset({"stage_b_required", "captcha_unsolvable", "bot_detection"})
_MAX_ATTEMPTS = 2

logger = logging.getLogger("pagerunner")

# Hard per-job watchdog (B-12): Playwright timeouts cover waits, but a wedged browser
# process can hang a call forever. After job.timeout_s + grace, SIGKILL the browser
# children; the in-flight call then fails and is reported as taxonomy `timeout`.
_WATCHDOG_GRACE_S = 30.0
# B-42: evidence screenshots are bounded so a wedged/modal page cannot hang the error path
# until the watchdog fires — success path gets a generous cap, the error path a short one
# (its screenshot is best-effort and always suppressed on failure).
_SCREENSHOT_TIMEOUT_MS = 30_000
_ERROR_SCREENSHOT_TIMEOUT_MS = 10_000
# B-35: cap for the element wait when screenshot_selector is set, so the fallback to a
# page screenshot happens quickly instead of burning the whole screenshot timeout.
_ELEMENT_SCREENSHOT_WAIT_CAP_MS = 10_000


class _Watchdog:
    """Timer that hard-kills the browser session when the deadline passes."""

    def __init__(self, session: BrowserSession, deadline_s: float, job: Job | None = None) -> None:
        self._session = session
        self._deadline_s = deadline_s
        self._job = job
        self.fired = threading.Event()
        # B-51: outcome of the best-effort device logout attempted before the hard kill
        self.logout_outcome: str | None = None
        self._timer = threading.Timer(deadline_s, self._fire)

    def start(self) -> None:
        self._timer.start()

    def cancel(self) -> None:
        self._timer.cancel()

    def _fire(self) -> None:
        self.fired.set()
        if self._job is not None and self._job.auth is not None:
            # B-51: best-effort logout BEFORE the kill — after SIGKILL the page is gone
            # and a single-user device would stay locked until its own session timeout
            with contextlib.suppress(Exception):
                self.logout_outcome = release_device_session(
                    self._session.page, self._session.context, self._job
                )
        try:
            killed = self._session.kill()
        except Exception:
            killed = 0
        logger.warning(
            "watchdog fired after %.0fs: hard-killed %d browser process(es)",
            self._deadline_s,
            killed,
        )


def run_job(
    raw: dict[str, Any],
    settings: Settings,
    *,
    store: ProfileStore | None = None,
    rng: random.Random | None = None,
    profile_subdir: str = "chromium",
) -> Result:
    """Validate, execute and verify one job; map errors onto the result contract.

    B-22: ``profile_subdir`` selects the persistent browser profile
    (``<profile_dir>/<profile_subdir>``) — with max_concurrency > 1 each worker passes its
    own subdir so no two browsers ever share one profile (chromium locks user-data-dir)."""
    started_at = datetime.now(UTC)
    job_id = str(raw.get("job_id") or "unknown")
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            video_out: list[str | None] = [None]
            job = validate_job(
                raw,
                allow_login=settings.allow_login_jobs,
                allowed_hosts=settings.allowed_hosts,
            )
            active_store = store if store is not None else ProfileStore(settings.profile_dir)
            active_store.ensure_private()
            # B-49: resolve an omitted auth.credential_ref from the job host via the
            # site_credentials mapping (explicit ref wins); happens BEFORE B-46 scoping
            resolve_auth_ref(job, site_credentials=SiteCredentialStore(settings.profile_dir))
            # B-46: domain scoping of vault refs — reject before any browser starts when the
            # job/step host is not in the referenced entry's allowed_hosts
            cred_store = (
                CredentialStore(settings.credentials_store) if job.auth is not None else None
            )
            enforce_ref_host_scoping(
                job,
                profile_store=active_store,
                credential_store=cred_store,
                site_profiles=SiteProfileStore(settings.profile_dir),
            )
            active_rng = rng if rng is not None else random.Random()
            final_url, screenshot, extracts, session_released, monitor_info = _execute(
                job,
                settings,
                active_store,
                active_rng,
                video_out=video_out,
                profile_subdir=profile_subdir,
            )
            details: dict[str, Any] = {}
            if extracts:
                details["extracts"] = extracts
            if monitor_info is not None:  # B-21
                details["monitor"] = monitor_info
            return Result(
                job_id=job.job_id,
                type=job.type,  # B-67
                status="success",
                screenshot=screenshot,
                final_url=final_url,
                video=video_out[0],
                started_at=started_at,
                finished_at=datetime.now(UTC),
                details=details or None,
                session_released=session_released,
            )
        except RunnerError as exc:
            if exc.taxonomy not in _RETRYABLE_TAXONOMIES or attempt == _MAX_ATTEMPTS:
                return _failure_result(
                    job_id, exc, started_at, video=video_out[0], job_type=raw.get("type")
                )
            time.sleep(2.0 * attempt)
    raise RuntimeError("unreachable: attempt loop always returns")


def maybe_skip_duplicate(raw: dict[str, Any], state_dir: Path) -> Result | None:
    """Return the cached terminal result when this job_id already completed (idempotency)."""
    job_id = str(raw.get("job_id") or "")
    if not job_id:
        return None
    return ProcessedJobs(state_dir).lookup(job_id)


def _report_url(url: str | None) -> str | None:
    """final_url as reported in the result: strip the query string. GET-form submissions put
    field values into the URL (observed live: success.html?name=...&email=...), and final_url
    is stored in the cloud result, the Pi journal and chat readbacks — values must not leak."""
    if not url:
        return url
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", parts.fragment))


def _release_session(job: Job, session: BrowserSession) -> str | None:
    """B-51: after an auth job, release the device session (logout_url/logout_selector +
    optional cookie drop) so a single-user device is not locked by a leftover session.
    None for jobs without an auth block. Best-effort, never raises."""
    if job.auth is None:
        return None
    with contextlib.suppress(Exception):
        return release_device_session(session.page, session.context, job)
    return "unknown"


def _execute(
    job: Job,
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    *,
    video_out: list[str | None] | None = None,
    profile_subdir: str = "chromium",
) -> tuple[str | None, str | None, list[dict[str, Any]], str | None, dict[str, Any] | None]:
    credentials = CredentialStore(settings.credentials_store) if job.auth is not None else None
    extracts: list[dict[str, Any]] = []
    monitor_info: dict[str, Any] | None = None  # B-21
    try:
        session = BrowserSession.launch(
            settings,
            viewport=ViewportSize(width=job.viewport_width, height=job.viewport_height),
            record_video=job.record_video,  # B-50 L1
            profile_subdir=profile_subdir,  # B-22
        )
    except Exception as exc:
        raise RunnerError(f"browser session failed to start: {exc}") from exc
    mask_selectors = job.auth.mask_selectors if job.auth is not None else []
    library = OverlayLibrary.from_settings(settings)
    botwalls = BotWallLibrary.from_settings(settings)  # B-36
    site_profiles = SiteProfileStore(settings.profile_dir)
    watchdog = _Watchdog(
        session, job.timeout_s + _WATCHDOG_GRACE_S, job=job
    )  # B-51: job for pre-kill logout
    watchdog.start()
    try:
        if job.type == "screenshot":
            run_screenshot(session.page, job, store, rng, library=library, botwalls=botwalls)
        elif job.type == "browse":
            run_browse(
                session.page,
                job,
                store,
                rng,
                credentials=credentials,
                library=library,
                site_profiles=site_profiles,
                extracts=extracts,
                artifact_dir=settings.artifact_dir,
                botwalls=botwalls,
            )
        elif job.type == "monitor":
            monitor_info = run_monitor(
                session.page,
                job,
                store,
                rng,
                settings.state_dir,
                credentials=credentials,
                library=library,
                botwalls=botwalls,
            )
        else:
            run_form_submit(
                session.page,
                job,
                store,
                rng,
                credentials=credentials,
                library=library,
                site_profiles=site_profiles,
                botwalls=botwalls,
            )
        screenshot = _capture_screenshot(
            session.page, settings, job, mask_selectors, timeout_ms=_SCREENSHOT_TIMEOUT_MS
        )
        # B-51: release the device session AFTER the evidence screenshot (logout navigates
        # away) and report the outcome in the result
        session_released = _release_session(job, session)
        return _report_url(session.page.url), screenshot, extracts, session_released, monitor_info
    except RunnerError as exc:
        if extracts:
            exc.details["extracts"] = extracts
        if monitor_info is not None:  # B-21
            exc.details["monitor"] = monitor_info
        if job.auth is not None:
            # B-51: also release on failure — a half-open device session would block the
            # next job; after a watchdog kill the pre-kill logout outcome is used
            if watchdog.fired.is_set():
                exc.details["session_released"] = watchdog.logout_outcome or "unknown"
            else:
                exc.details["session_released"] = _release_session(job, session)
        # B-42 bugfix: threading.Event is always truthy as an object — must use is_set(),
        # otherwise EVERY error was remapped to `timeout` (and spuriously retried) even
        # when the watchdog never fired
        if watchdog.fired.is_set():
            remapped = RunnerTimeout(
                f"watchdog: hard-killed hanging browser after "
                f"{job.timeout_s + _WATCHDOG_GRACE_S:.0f}s (was {exc.taxonomy}: {exc.message})"
            )
            # B-42: keep the original details (incl. B-40 extracts) and record the real
            # cause as original_taxonomy — the remap must not lose evidence
            remapped.details = dict(exc.details)
            remapped.details["original_taxonomy"] = exc.taxonomy
            exc = remapped
        with contextlib.suppress(Exception):
            # B-42: bounded — a modal/consent page must not hang the error path until the
            # watchdog; the screenshot here is best-effort
            exc.details["screenshot"] = _capture_screenshot(
                session.page,
                settings,
                job,
                mask_selectors,
                timeout_ms=_ERROR_SCREENSHOT_TIMEOUT_MS,
            )
        raise exc
    except PlaywrightError as exc:
        err: RunnerError
        if watchdog.fired.is_set():
            err = RunnerTimeout("watchdog: hard-killed hanging browser (browser closed mid-call)")
        else:
            # wrap so the failure gets a proper taxonomy and any B-40 extracts ride along in
            # details instead of being lost with the raw Playwright error (B-42)
            err = RunnerError(f"browser error: {exc}")
        if extracts:
            err.details["extracts"] = extracts
        if job.auth is not None:
            # B-51: failure path — report the session-release outcome alongside the error
            if watchdog.fired.is_set():
                err.details["session_released"] = watchdog.logout_outcome or "unknown"
            else:
                err.details["session_released"] = _release_session(job, session)
        raise err from exc
    finally:
        watchdog.cancel()
        # B-50 L1: grab the video source path BEFORE closing — page.video.path() raises
        # "Event loop is closed" once playwright.stop() ran
        raw_video = (
            _video_source(session.page) if (video_out is not None and job.record_video) else None
        )
        session.close()
        if video_out is not None and job.record_video:
            # Playwright finalizes the .webm on context close; move it into artifacts
            video_out[0] = _finalize_video(raw_video, job, settings)


def _capture_screenshot(
    page: Page,
    settings: Settings,
    job: Job,
    mask_selectors: list[str] | None = None,
    timeout_ms: float | None = None,
) -> str:
    harden_artifact_dir(settings.artifact_dir)  # B-66: mkdir + 0700
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", job.job_id)
    extension = "jpg" if job.image_format == "jpeg" else "png"
    path = settings.artifact_dir / f"{safe_id}.{extension}"
    kwargs: dict[str, Any] = {}
    if timeout_ms is not None:
        kwargs["timeout"] = timeout_ms  # B-42: bound the call, never hang on a modal page
    if job.image_format == "jpeg":
        kwargs["type"] = "jpeg"
        kwargs["quality"] = job.image_quality
    if mask_selectors:
        kwargs["mask"] = [page.locator(selector) for selector in mask_selectors]
        kwargs["mask_color"] = "#000000"
    if job.screenshot_selector:
        # B-35: element screenshot — first visible match (same resolution as B-41 steps),
        # auto-scrolled into view by Playwright; full_page does not apply to element shots.
        # The element wait is capped so a missing element falls back quickly.
        locator = page.locator(job.screenshot_selector).filter(visible=True).first
        element_kwargs = dict(kwargs)
        if timeout_ms is not None:
            element_kwargs["timeout"] = min(timeout_ms, _ELEMENT_SCREENSHOT_WAIT_CAP_MS)
        try:
            locator.screenshot(path=str(path), **element_kwargs)
            _chmod_owner_only(path)  # B-66: evidence is owner-only
            return str(path)
        except PlaywrightError as exc:
            # best-effort evidence: an uncapturable element must not cost the job its
            # screenshot — fall back to the normal page screenshot
            logger.warning(
                "screenshot_selector %r not capturable (%s); falling back to page screenshot",
                job.screenshot_selector,
                exc,
            )
    page.screenshot(path=str(path), full_page=job.full_page, **kwargs)
    _chmod_owner_only(path)  # B-66: evidence is owner-only (was 0664 before)
    return str(path)


def _chmod_owner_only(path: Path) -> None:
    """B-66: evidence files are owner-only (0600). Best-effort with a warning — a
    missing/unwritable file must not fail the job's evidence path."""
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        logger.warning("cannot chmod %s to 0600: %s", path, exc)


def _video_source(page: Page) -> str | None:
    """B-50: path of the page's video recording, captured while the playwright event loop is
    still alive (calling page.video.path() after playwright.stop() raises). Best-effort."""
    try:
        video = page.video
        if video is None:
            return None
        return str(video.path())
    except Exception:
        return None


def _finalize_video(src_hint: str | None, job: Job, settings: Settings) -> str | None:
    """B-50 L1: after context close, move Playwright's .webm to artifacts/<job_id>.webm (0600).
    Falls back to the newest .webm in the record dir when the hint path is unusable.
    Best-effort: never raises, returns None when no video was recorded."""
    try:
        harden_artifact_dir(settings.artifact_dir)  # B-66: mkdir + 0700
        src = Path(src_hint) if src_hint else None
        if src is None or not src.is_file():
            tmp_dir = settings.artifact_dir / ".video-tmp"
            if tmp_dir.is_dir():
                candidates = sorted(
                    tmp_dir.glob("*.webm"), key=lambda p: p.stat().st_mtime, reverse=True
                )
                src = candidates[0] if candidates else None
        if src is None or not src.is_file():
            return None
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", job.job_id)
        dst = settings.artifact_dir / f"{safe_id}.webm"
        shutil.move(str(src), str(dst))
        os.chmod(dst, 0o600)
        logger.info("job video recorded", extra={"job_id": job.job_id, "video": str(dst)})
        return str(dst)
    except Exception as exc:
        logger.warning("video finalize failed (best-effort): %s", exc)
        return None


def _failure_result(
    job_id: str,
    error: RunnerError,
    started_at: datetime,
    *,
    video: str | None = None,
    job_type: Any = None,
) -> Result:
    status = "stage_b_required" if error.taxonomy in _STAGE_B_TAXONOMIES else "failed"
    raw_screenshot = error.details.get("screenshot")
    screenshot_path = raw_screenshot if isinstance(raw_screenshot, str) else None
    if video is not None:
        error.details["video"] = video  # evidence path rides in details on failure
    return Result(
        job_id=job_id,
        type=str(job_type) if job_type else None,  # B-67
        status=status,
        error=ErrorPayload(
            taxonomy=error.taxonomy,
            message=error.message,
            job_id=job_id,
            details=error.details,
            screenshot=screenshot_path,
        ),
        screenshot=screenshot_path,
        started_at=started_at,
        finished_at=datetime.now(UTC),
    )

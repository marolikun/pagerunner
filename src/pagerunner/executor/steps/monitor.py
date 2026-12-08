from __future__ import annotations

import difflib
import hashlib
import logging
import os
import random
import re
from pathlib import Path
from typing import Any

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ...errors import PageStructureChanged, RunnerError
from ...models.job import Job
from ...session.credentials import CredentialStore
from ...session.profile import ProfileStore
from ..botwalls import BotWallLibrary, check_bot_wall
from ..human import humanize_motion
from ..overlays import OverlayLibrary
from .form_submit import _accept_cookies, _navigate
from .login import run_login

logger = logging.getLogger("pagerunner")

# B-21 monitor jobs: navigate (optional auth) -> read the watched content -> compare with
# the baseline stored on the Pi (<state_dir>/monitor/<job_id>.<what>.txt, 0600) -> report
# changed/baseline_created. The result carries ONLY hashes and counts, never page content
# (the watched page can be a post-login LAN device page).

_WATCH_WAIT_S = 15


def _baseline_dir(state_dir: Path) -> Path:
    path = state_dir / "monitor"
    try:
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
    except OSError as exc:
        raise RunnerError(f"cannot create monitor baseline dir {path}: {exc}") from exc
    return path


def _baseline_file(state_dir: Path, job: Job) -> Path:
    # stable key across polls: watch_name (job_id must be fresh per enqueue — intake 409 /
    # --job-file dedupe — so job_id alone would create a new baseline on every run)
    key = job.watch_name or job.job_id
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", key)
    return _baseline_dir(state_dir) / f"{safe_id}.{job.watch_what}.txt"


def _read_watched(page: Page, job: Job) -> str:
    """Whole-page or subtree (watch_selector) text/html, clamped to watch_max_chars."""
    timeout_ms = min(job.timeout_s, _WATCH_WAIT_S) * 1000
    if job.watch_selector:
        locator = page.locator(job.watch_selector).filter(visible=True).first
        try:
            locator.wait_for(state="visible", timeout=timeout_ms)
            content = (
                locator.inner_text(timeout=timeout_ms)
                if job.watch_what == "text"
                else locator.inner_html(timeout=timeout_ms)
            )
        except PlaywrightTimeoutError as exc:
            raise PageStructureChanged(
                f"monitor: watch selector not found/visible: {job.watch_selector}"
            ) from exc
    else:
        content = (
            page.inner_text("body", timeout=timeout_ms)
            if job.watch_what == "text"
            else page.locator("html").inner_html(timeout=timeout_ms)
        )
    return content[: job.watch_max_chars]


def _diff_line_count(old: str, new: str) -> int:
    """Number of differing lines (difflib unified diff opcodes that are not 'equal').
    Content is clamped to watch_max_chars, so this stays cheap."""
    if old == new:
        return 0
    sm = difflib.SequenceMatcher(a=old.splitlines(), b=new.splitlines(), autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")


def run_monitor(
    page: Page,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    state_dir: Path,
    credentials: CredentialStore | None = None,
    library: OverlayLibrary | None = None,
    botwalls: BotWallLibrary | None = None,
) -> dict[str, Any]:
    """B-21: run one monitor pass and return the report dict for Result.details["monitor"].

    Navigate -> optional login (C2) -> cookie banner -> bot-wall scan -> read watched
    content -> compare with baseline. First run (or reset_baseline) stores the baseline
    and reports changed=false, baseline_created=true.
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

    content = _read_watched(page, job)
    check_bot_wall(page, botwalls, context="after watch read")

    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    path = _baseline_file(state_dir, job)
    baseline: str | None = None
    baseline_created = False
    if path.exists() and not job.reset_baseline:
        baseline = path.read_text(encoding="utf-8")
    if baseline is None:
        path.write_text(content, encoding="utf-8")
        os.chmod(path, 0o600)
        baseline = content
        baseline_created = True
        logger.info("monitor %s: baseline created (%d chars)", job.job_id, len(content))
    baseline_hash = hashlib.sha256(baseline.encode("utf-8")).hexdigest()
    changed = content != baseline
    diff_lines = _diff_line_count(baseline, content) if changed else 0
    logger.info(
        "monitor %s: changed=%s baseline_created=%s chars=%d diff_lines=%d",
        job.job_id,
        changed,
        baseline_created,
        len(content),
        diff_lines,
    )
    return {
        "changed": changed,
        "baseline_created": baseline_created,
        "watch_name": job.watch_name or job.job_id,
        "what": job.watch_what,
        "selector": job.watch_selector,
        "chars": len(content),
        "sha256": content_hash,
        "baseline_sha256": baseline_hash,
        "diff_lines": diff_lines,
        "baseline_path": str(path),
    }

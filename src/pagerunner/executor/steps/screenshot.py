from __future__ import annotations

import contextlib
import random

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from ...models.job import Job
from ...session.profile import ProfileStore
from ..botwalls import BotWallLibrary, check_bot_wall
from ..human import human_pause, humanize_motion
from ..overlays import OverlayLibrary
from .form_submit import _accept_cookies, _navigate

_NETWORK_IDLE_WAIT_S = 10.0


def run_screenshot(
    page: Page,
    job: Job,
    store: ProfileStore,
    rng: random.Random,
    library: OverlayLibrary | None = None,
    botwalls: BotWallLibrary | None = None,
) -> None:
    """Navigate → auto-accept cookie banner → settle → done. The screenshot itself is captured
    by the runner after this step returns (always, success or failure)."""
    _navigate(page, job, botwalls=botwalls)
    humanize_motion(page, rng)
    _accept_cookies(page, job, rng, library=library)
    check_bot_wall(page, botwalls, context="after cookie banner")  # B-36
    # Best experience: let lazy content finish loading before the screenshot (best-effort).
    with contextlib.suppress(PlaywrightError):
        page.wait_for_load_state("networkidle", timeout=_NETWORK_IDLE_WAIT_S * 1000)
    human_pause(rng)

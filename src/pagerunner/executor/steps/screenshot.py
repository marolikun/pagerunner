from __future__ import annotations

import random

from playwright.sync_api import Page

from ...models.job import Job
from ...session.profile import ProfileStore
from ..human import human_pause, humanize_motion
from .form_submit import _accept_cookies, _navigate


def run_screenshot(page: Page, job: Job, store: ProfileStore, rng: random.Random) -> None:
    """Navigate → optional cookie banner → settle. The screenshot itself is captured by the
    runner after this step returns (always, success or failure)."""
    _navigate(page, job)
    humanize_motion(page, rng)
    _accept_cookies(page, job, rng)
    human_pause(rng)

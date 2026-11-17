from __future__ import annotations

import random
import time

from playwright.sync_api import Page


def human_pause(rng: random.Random) -> None:
    time.sleep(rng.uniform(0.3, 1.5))


def humanize_motion(page: Page, rng: random.Random) -> None:
    """Occasional scrolling and realistic mouse movement between interactions."""
    page.mouse.move(rng.randint(100, 1100), rng.randint(100, 700), steps=rng.randint(3, 9))
    page.mouse.wheel(0, rng.randint(120, 480))
    time.sleep(rng.uniform(0.3, 1.0))

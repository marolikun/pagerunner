from __future__ import annotations

import contextlib
from dataclasses import dataclass

from playwright.sync_api import BrowserContext, Page, Playwright, ViewportSize, sync_playwright

from ..config import Settings

_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.6778.85 Safari/537.36"
)
_WEBDRIVER_NEUTRALIZER = "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"


@dataclass
class BrowserSession:
    """Persistent Chromium context (cookies/history survive restarts)."""

    playwright: Playwright
    context: BrowserContext
    page: Page

    @classmethod
    def launch(cls, settings: Settings, viewport: ViewportSize | None = None) -> BrowserSession:
        playwright = sync_playwright().start()
        try:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(settings.profile_dir / "chromium"),
                headless=settings.headless,
                user_agent=_USER_AGENT,
                viewport=viewport or ViewportSize(width=1280, height=800),
                args=["--disable-blink-features=AutomationControlled"],
            )
        except Exception:
            playwright.stop()
            raise
        context.add_init_script(_WEBDRIVER_NEUTRALIZER)
        page = context.pages[0] if context.pages else context.new_page()
        return cls(playwright=playwright, context=context, page=page)

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.context.close()
        with contextlib.suppress(Exception):
            self.playwright.stop()

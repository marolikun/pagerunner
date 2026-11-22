from __future__ import annotations

import random
from typing import Any
from unittest.mock import MagicMock

from pagerunner.executor.steps.form_submit import _ACCEPT_ALL_SELECTORS, _accept_cookies
from pagerunner.models.job import Job


def _job(**kw: Any) -> Job:
    raw = {"job_id": "ck-1", "type": "screenshot", "url": "https://example.com"}
    raw.update(kw)
    return Job.model_validate(raw)


def _page_with_locator(locator: MagicMock) -> MagicMock:
    page = MagicMock()
    page.locator.return_value.first = locator
    return page


def test_accept_cookies_uses_builtin_list_and_clicks() -> None:
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1))
    selector = page.locator.call_args[0][0]
    assert selector == ", ".join(_ACCEPT_ALL_SELECTORS)
    locator.wait_for.assert_called_once()
    locator.click.assert_called_once()


def test_accept_cookies_explicit_selector_wins() -> None:
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(cookie_banner_selector="#my-accept"), random.Random(1))
    assert page.locator.call_args[0][0] == "#my-accept"
    locator.click.assert_called_once()


def test_accept_cookies_disabled_does_nothing() -> None:
    page = MagicMock()
    _accept_cookies(page, _job(accept_cookies=False), random.Random(1))
    page.locator.assert_not_called()


def test_accept_cookies_no_banner_is_silent() -> None:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    locator = MagicMock()
    locator.wait_for.side_effect = PlaywrightTimeoutError("timeout")
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1))  # must not raise
    locator.click.assert_not_called()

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
    frame = MagicMock()
    chain = frame.locator.return_value
    chain.first = locator
    chain.filter.return_value.first = locator  # code uses locator(...).filter(visible=True).first
    page = MagicMock()
    page.frames = [frame]
    return page


def test_accept_cookies_uses_builtin_list_and_clicks() -> None:
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1))
    selector = page.frames[0].locator.call_args[0][0]
    # built-ins first, then the shadow-piercing variant of each built-in
    builtin_join = ", ".join(_ACCEPT_ALL_SELECTORS)
    assert selector.startswith(builtin_join + ", ")
    assert _ACCEPT_ALL_SELECTORS[0] + " :is(" in selector
    locator.wait_for.assert_called_once()
    locator.click.assert_called_once()


def test_accept_cookies_explicit_selector_wins() -> None:
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(cookie_banner_selector="#my-accept"), random.Random(1))
    used = page.frames[0].locator.call_args[0][0]
    assert used.startswith("#my-accept, #my-accept :is(")
    locator.click.assert_called_once()


def test_accept_cookies_disabled_does_nothing() -> None:
    page = MagicMock()
    _accept_cookies(page, _job(accept_cookies=False), random.Random(1))
    page.frames[0].locator.assert_not_called()


def test_accept_cookies_no_banner_is_silent() -> None:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    locator = MagicMock()
    locator.wait_for.side_effect = PlaywrightTimeoutError("timeout")
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1))  # must not raise
    locator.click.assert_not_called()


def test_accept_cookies_searches_iframes_too() -> None:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    main_locator = MagicMock()
    main_locator.wait_for.side_effect = PlaywrightTimeoutError("no banner in main frame")
    iframe_locator = MagicMock()
    main_frame = MagicMock()
    main_frame.locator.return_value.first = main_locator
    main_frame.locator.return_value.filter.return_value.first = main_locator
    iframe = MagicMock()
    iframe.locator.return_value.first = iframe_locator
    iframe.locator.return_value.filter.return_value.first = iframe_locator
    page = MagicMock()
    page.frames = [main_frame, iframe]

    _accept_cookies(page, _job(), random.Random(1))
    main_locator.click.assert_not_called()
    iframe_locator.wait_for.assert_called_once()
    iframe_locator.click.assert_called_once()


def test_accept_cookies_frame_budget_exhausted_is_silent() -> None:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    locator = MagicMock()
    locator.wait_for.side_effect = PlaywrightTimeoutError("timeout")
    frame = MagicMock()
    frame.locator.return_value.first = locator
    frame.locator.return_value.filter.return_value.first = locator
    page = MagicMock()
    page.frames = [frame, frame, frame]

    _accept_cookies(page, _job(), random.Random(1))  # must not raise
    locator.click.assert_not_called()


def test_paywall_overlay_texts_are_in_builtin_list() -> None:
    joined = ", ".join(_ACCEPT_ALL_SELECTORS)
    for text in (
        "Weiter mit Werbung",
        "Mit Werbung fortfahren",
        "Weiter ohne Abo",
        "Akzeptieren und weiter",
        "Continue with ads",
        "Continue for free",
        "Accept and continue",
    ):
        assert text in joined

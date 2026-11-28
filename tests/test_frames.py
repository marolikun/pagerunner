from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pagerunner.errors import SelectorNotFound
from pagerunner.executor.steps.browse import _extract, _resolve_frame, _run_step
from pagerunner.models.job import BrowseStep, Job
from pagerunner.session.profile import ProfileStore


class FakeLocator:
    def __init__(self) -> None:
        self.clicked = False
        self.value = ""

    def filter(self, **kwargs: Any) -> FakeLocator:
        return self

    @property
    def first(self) -> FakeLocator:
        return self

    def wait_for(self, **kwargs: Any) -> None:
        return None

    def click(self, **kwargs: Any) -> None:
        self.clicked = True

    def press(self, char: str) -> None:
        self.value += char

    def input_value(self) -> str:
        return self.value

    def inner_text(self, timeout: int | None = None) -> str:
        return "frame text"


class FakeFrame:
    def __init__(self, name: str = "", url: str = "", locator: FakeLocator | None = None) -> None:
        self.name = name
        self.url = url
        self._locator = locator or FakeLocator()
        self.text = ""

    def locator(self, selector: str) -> FakeLocator:
        return self._locator

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        return self.text

    def get_by_text(self, text: str, exact: bool = False) -> FakeLocator:
        return self._locator


class FakeFramesPage:
    def __init__(self, frames: list[FakeFrame]) -> None:
        self.frames = frames
        self._locator = FakeLocator()
        self.waits: list[int] = []

    def locator(self, selector: str) -> FakeLocator:
        return self._locator

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        return "page text"

    def wait_for_timeout(self, ms: int) -> None:
        self.waits.append(ms)


MAIN = FakeFrame(name="main", url="http://192.168.0.17/link.html")
LEFT = FakeFrame(name="left", url="http://192.168.0.17/left.html")


def _page() -> FakeFramesPage:
    return FakeFramesPage([FakeFrame(name="", url="http://192.168.0.17/"), LEFT, MAIN])


def _job() -> Job:
    return Job.model_validate(
        {
            "job_id": "frame-1",
            "type": "browse",
            "url": "http://192.168.0.17/",
            "steps": [{"action": "screenshot"}],
        }
    )


def test_resolve_frame_by_name_index_and_url() -> None:
    page = _page()
    main_frame = _resolve_frame(page, "main")  # type: ignore[arg-type]
    by_index = _resolve_frame(page, "2")  # type: ignore[arg-type]
    by_url = _resolve_frame(page, "left.html")  # type: ignore[arg-type]
    assert main_frame is by_index
    assert main_frame.name == "main"
    assert by_url.name == "left"
    with pytest.raises(SelectorNotFound, match="frame not found"):
        _resolve_frame(page, "gibts-nicht")  # type: ignore[arg-type]


def test_click_step_uses_target_frame() -> None:
    page = _page()
    main_loc = FakeLocator()
    MAIN._locator = main_loc
    step = BrowseStep.model_validate({"action": "click", "selector": "div.flipsw", "frame": "main"})
    store = ProfileStore(Path("/tmp/does-not-matter"))
    _run_step(page, step, _job(), store, random.Random(1), 1)  # type: ignore[arg-type]
    assert main_loc.clicked
    assert not page._locator.clicked  # main-frame locator untouched


def test_extract_in_frame_with_offset() -> None:
    page = _page()
    MAIN.text = "0123456789ABCDEF"
    step = BrowseStep.model_validate(
        {"action": "extract", "what": "text", "frame": "main", "offset": 5, "max_chars": 10}
    )
    extracts: list[dict[str, Any]] = []
    _extract(page, step, _job(), 1, extracts, None, frame=MAIN)  # type: ignore[arg-type]
    rec = extracts[0]
    assert rec["frame"] == "main"
    assert rec["offset"] == 5
    assert rec["full_chars"] == 16
    assert rec["chars"] == 10
    assert rec["preview"] == "56789ABCDE"


def test_model_rejects_frame_on_goto_and_offset_on_click() -> None:
    with pytest.raises(ValidationError, match="does not support a frame"):
        BrowseStep.model_validate({"action": "goto", "url": "http://x/", "frame": "main"})
    with pytest.raises(ValidationError, match="offset is only valid"):
        BrowseStep.model_validate({"action": "click", "selector": "#a", "offset": 5})
    ok = BrowseStep.model_validate({"action": "click", "selector": "#a", "frame": "main"})
    assert ok.frame == "main"

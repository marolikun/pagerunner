from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError

from pagerunner.config import Settings, load_settings
from pagerunner.errors import BotDetection, CaptchaUnsolvable
from pagerunner.executor.botwalls import (
    BUILTIN_TEXT_PATTERNS,
    BUILTIN_URL_PATTERNS,
    BotWallLibrary,
    check_bot_wall,
    packaged_patterns_path,
    read_pattern_file,
    scan_page,
)


class FakeFrame:
    def __init__(self, url: str = "", text: str = "", *, raises: bool = False) -> None:
        self.url = url
        self._text = text
        self._raises = raises

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        if self._raises:
            raise PlaywrightError("frame detached")
        return self._text


class FakePage:
    def __init__(self, frames: list[FakeFrame], url: str = "http://example.test/") -> None:
        self.frames = frames
        self.url = url


def _library(*extra_files: Path) -> BotWallLibrary:
    return BotWallLibrary(files=tuple(extra_files))


def test_read_pattern_file_parses_prefixes_and_skips_noise(tmp_path: Path) -> None:
    f = tmp_path / "patterns.txt"
    f.write_text(
        "# comment\n"
        "\n"
        "url: EU.FRCAPI.COM\n"
        "text: Checking Your Browser\n"
        "no-prefix-line\n"
        "url:\n"
        "text: verify you are human\n",
        encoding="utf-8",
    )
    assert read_pattern_file(f) == [
        ("url", "eu.frcapi.com"),
        ("text", "checking your browser"),
        ("text", "verify you are human"),
    ]
    assert read_pattern_file(None) == []
    assert read_pattern_file(tmp_path / "missing.txt") == []


def test_library_merges_builtins_and_files_with_dedup(tmp_path: Path) -> None:
    f = tmp_path / "extra.txt"
    f.write_text("url: frcapi.com\ntext: unusual traffic\ntext: my own wall\n", encoding="utf-8")
    patterns = _library(f).patterns()
    # built-ins present
    assert ("url", "frcapi.com") in patterns
    assert ("text", "checking your browser") in patterns
    # file entry added, duplicates of built-ins not repeated
    assert ("text", "my own wall") in patterns
    assert patterns.count(("url", "frcapi.com")) == 1
    assert patterns.count(("text", "unusual traffic")) == 1
    # built-ins unchanged
    assert len([p for p in patterns if p[0] == "url"]) >= len(BUILTIN_URL_PATTERNS)
    assert len([p for p in patterns if p[0] == "text"]) >= len(BUILTIN_TEXT_PATTERNS)


def test_from_settings_uses_packaged_file_by_default() -> None:
    lib = BotWallLibrary.from_settings(Settings())
    assert packaged_patterns_path() is not None
    assert lib.files == (packaged_patterns_path(),)


def test_from_settings_env_override(tmp_path: Path) -> None:
    custom = tmp_path / "custom.txt"
    custom.write_text("text: custom wall\n", encoding="utf-8")
    settings = load_settings(env={"PAGE_RUNNER_BOT_WALL_PATTERNS_FILE": str(custom)})
    assert settings.bot_wall_patterns_file == custom
    lib = BotWallLibrary.from_settings(settings)
    assert lib.files == (custom,)
    assert ("text", "custom wall") in lib.patterns()


def test_scan_detects_captcha_frame_url() -> None:
    page: Any = FakePage(
        frames=[
            FakeFrame(url="https://weact.campact.de/petitions/x"),
            FakeFrame(url="https://eu.frcapi.com/api/v2/captcha/widget?origin=weact.campact.de"),
        ]
    )
    hit = scan_page(page, _library())
    assert hit is not None
    assert hit.kind == "captcha_frame"
    assert hit.pattern == "frcapi.com"
    assert "frcapi.com" in hit.location


def test_scan_detects_generic_captcha_path_in_frame_url() -> None:
    page: Any = FakePage(frames=[FakeFrame(url="http://127.0.0.1:8765/captcha/widget.html")])
    hit = scan_page(page, _library())
    assert hit is not None
    assert hit.kind == "captcha_frame"
    assert hit.pattern in ("/captcha/widget", "/captcha/")


def test_scan_detects_bot_wall_text_in_main_frame() -> None:
    page: Any = FakePage(
        frames=[FakeFrame(url="https://www.zeit.de/", text="Checking your browser — please wait.")]
    )
    hit = scan_page(page, _library())
    assert hit is not None
    assert hit.kind == "bot_wall_text"
    assert hit.pattern == "checking your browser"


def test_scan_detects_bot_wall_text_in_child_frame() -> None:
    page: Any = FakePage(
        frames=[
            FakeFrame(url="https://example.com/", text="normal article text"),
            FakeFrame(url="https://challenges.cloudflare.com/x", text="Verify you are human"),
        ]
    )
    hit = scan_page(page, _library())
    assert hit is not None
    # url pattern matches first for the challenge frame
    assert hit.kind == "captcha_frame"


def test_scan_text_hit_when_no_url_match() -> None:
    page: Any = FakePage(
        frames=[
            FakeFrame(url="https://example.com/", text="hello"),
            FakeFrame(url="https://cdn.example.com/widget", text="Attention required!"),
        ]
    )
    hit = scan_page(page, _library())
    assert hit is not None
    assert hit.kind == "bot_wall_text"
    assert hit.pattern == "attention required"


def test_scan_returns_none_on_clean_page() -> None:
    page: Any = FakePage(
        frames=[
            FakeFrame(
                url="https://example.com/article", text="A normal news article about captchas."
            )
        ]
    )
    assert scan_page(page, _library()) is None


def test_scan_skips_frames_that_raise() -> None:
    page: Any = FakePage(
        frames=[
            FakeFrame(url="https://a.example/", raises=True),
            FakeFrame(url="https://b.example/", text="all good"),
        ]
    )
    assert scan_page(page, _library()) is None


def test_check_bot_wall_raises_captcha_unsolvable_with_details() -> None:
    page: Any = FakePage(frames=[FakeFrame(url="https://eu.frcapi.com/api/v2/captcha/widget")])
    with pytest.raises(CaptchaUnsolvable) as excinfo:
        check_bot_wall(page, _library(), context="after step 3 (extract)")
    payload: dict[str, Any] = excinfo.value.to_dict("job-1")
    assert payload["taxonomy"] == "captcha_unsolvable"
    wall = excinfo.value.details["bot_wall"]
    assert wall["kind"] == "captcha_frame"
    assert wall["pattern"] == "frcapi.com"
    assert wall["context"] == "after step 3 (extract)"
    assert "frcapi.com" in excinfo.value.message


def test_check_bot_wall_raises_bot_detection_for_text() -> None:
    page: Any = FakePage(
        frames=[FakeFrame(url="https://www.zeit.de/", text="Checking your browser")]
    )
    with pytest.raises(BotDetection) as excinfo:
        check_bot_wall(page, _library(), context="navigation to https://www.zeit.de/")
    assert excinfo.value.to_dict("j")["taxonomy"] == "bot_detection"
    assert excinfo.value.details["bot_wall"]["kind"] == "bot_wall_text"


def test_check_bot_wall_none_library_is_noop() -> None:
    page: Any = FakePage(
        frames=[FakeFrame(url="https://eu.frcapi.com/x", text="checking your browser")]
    )
    check_bot_wall(page, None, context="anything")  # must not raise


def test_check_bot_wall_clean_page_passes() -> None:
    page: Any = FakePage(frames=[FakeFrame(url="https://example.com/", text="hello world")])
    check_bot_wall(page, _library(), context="after step 1")


class _LateUrlFrame:
    """Simulates a frameset child frame whose URL is only committed once its document
    has loaded (frame.url is still empty right after the top page's domcontentloaded)."""

    def __init__(self, url_once_loaded: str, text: str) -> None:
        self.url = ""
        self._url_once_loaded = url_once_loaded
        self._text = text

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        self.url = self._url_once_loaded  # committed by the time the DOM read returns
        return self._text


def test_scan_upgrades_text_hit_to_captcha_frame_when_url_commits_late() -> None:
    # live case from the Pi (2026-12-08, job b36-live-capframe-0001): the widget frame's
    # text matched before its /captcha/ URL was visible — the post-read URL re-check
    # must still classify it as captcha_frame
    page: Any = FakePage(
        frames=[
            FakeFrame(url="http://127.0.0.1:8765/captcha_frame.html", text=""),
            _LateUrlFrame("http://127.0.0.1:8765/captcha/widget.html", "Verify you are human"),  # type: ignore[list-item]
        ]
    )
    hit = scan_page(page, _library())
    assert hit is not None
    assert hit.kind == "captcha_frame"
    assert "/captcha/" in hit.location

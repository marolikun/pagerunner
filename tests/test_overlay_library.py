from __future__ import annotations

import random
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from pagerunner.config import load_settings
from pagerunner.executor.overlays import (
    BUILTIN_ACCEPT_ALL_SELECTORS,
    OverlayLibrary,
    packaged_library_path,
    read_selector_file,
    text_selector_from_element,
)
from pagerunner.executor.steps.form_submit import _ACCEPT_ALL_SELECTORS, _accept_cookies
from pagerunner.models.job import Job


def _write(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _job(**kw: Any) -> Job:
    raw = {"job_id": "ov-1", "type": "screenshot", "url": "https://example.com"}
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


def test_read_selector_file_skips_comments_blanks_missing(tmp_path: Path) -> None:
    lib = _write(
        tmp_path / "lib.txt",
        [
            "# comment",
            "",
            "  button:has-text('Neu')  ",
            "# another",
            "#onetrust-accept-btn-handler",
        ],
    )
    # "# " (hash+space) is a comment; a plain "#id" is a CSS selector and must be kept
    assert read_selector_file(lib) == ["button:has-text('Neu')", "#onetrust-accept-btn-handler"]
    assert read_selector_file(tmp_path / "missing.txt") == []
    assert read_selector_file(None) == []


def test_selectors_merges_builtin_files_learned_with_dedup(tmp_path: Path) -> None:
    lib_file = _write(
        tmp_path / "lib.txt",
        ["# c", "button:has-text('Neu')", BUILTIN_ACCEPT_ALL_SELECTORS[0]],
    )
    learned = _write(tmp_path / "learned.txt", ["a:has-text('Gelernt')", "button:has-text('Neu')"])
    library = OverlayLibrary(files=(lib_file,), learned_file=learned)
    selectors = library.selectors()
    assert selectors[: len(BUILTIN_ACCEPT_ALL_SELECTORS)] == BUILTIN_ACCEPT_ALL_SELECTORS
    assert "button:has-text('Neu')" in selectors
    assert "a:has-text('Gelernt')" in selectors
    assert selectors.count("button:has-text('Neu')") == 1
    assert selectors.count(BUILTIN_ACCEPT_ALL_SELECTORS[0]) == 1


def test_builtin_alias_still_exported() -> None:
    assert _ACCEPT_ALL_SELECTORS is BUILTIN_ACCEPT_ALL_SELECTORS
    assert "Akzeptieren und weiter" in ", ".join(BUILTIN_ACCEPT_ALL_SELECTORS)


def test_learn_appends_dedups_best_effort(tmp_path: Path) -> None:
    learned = tmp_path / "sub" / "learned.txt"
    library = OverlayLibrary(files=(), learned_file=learned)
    assert library.learn("button:has-text('Neu')") is True
    assert library.learn("button:has-text('Neu')") is False  # already learned
    assert library.learn(BUILTIN_ACCEPT_ALL_SELECTORS[0]) is False  # already builtin
    assert library.learn("   ") is False
    assert read_selector_file(learned) == ["button:has-text('Neu')"]
    # unwritable target (parent path is a file) -> False, never raises
    blocker = _write(tmp_path / "blocker", ["x"])
    stuck = OverlayLibrary(files=(), learned_file=blocker / "learned.txt")
    assert stuck.learn("a:has-text('Y')") is False
    # no learned file configured -> False
    assert OverlayLibrary(files=(), learned_file=None).learn("x") is False


def test_from_settings_env_overrides_and_defaults(tmp_path: Path) -> None:
    settings = load_settings(
        env={
            "PAGE_RUNNER_STATE_DIR": str(tmp_path / "state"),
            "PAGE_RUNNER_OVERLAY_LIBRARY_FILE": str(tmp_path / "lib.txt"),
            "PAGE_RUNNER_LEARNED_SELECTORS_FILE": str(tmp_path / "learned.txt"),
        }
    )
    library = OverlayLibrary.from_settings(settings)
    assert library.files == (tmp_path / "lib.txt",)
    assert library.learned_file == tmp_path / "learned.txt"

    default_settings = load_settings(env={"PAGE_RUNNER_STATE_DIR": str(tmp_path / "state2")})
    default_library = OverlayLibrary.from_settings(default_settings)
    assert default_library.learned_file == tmp_path / "state2" / "learned_overlay_selectors.txt"
    packaged = packaged_library_path()
    if packaged is not None:  # repo checkout ships data/overlay_selectors.txt
        assert packaged in default_library.files
        assert "Akzeptieren und weiter" in ", ".join(default_library.selectors())


def test_text_selector_from_element() -> None:
    assert (
        text_selector_from_element("BUTTON", "  Akzeptieren und weiter ")
        == "button:has-text('Akzeptieren und weiter')"
    )
    assert text_selector_from_element("a", "Accept all") == "a:has-text('Accept all')"
    # custom elements (tag contains '-') are learnable too — piercing makes them clickable
    assert (
        text_selector_from_element("custom-button", "Akzeptieren und weiter")
        == "custom-button:has-text('Akzeptieren und weiter')"
    )
    assert text_selector_from_element("div", "x") is None  # only button/a/custom elements
    assert text_selector_from_element("button", "") is None
    assert text_selector_from_element("button", "x" * 100) is None  # too long
    assert text_selector_from_element("button", "it's") is None  # quote would break CSS


def test_accept_cookies_learns_explicit_and_derived_selector(tmp_path: Path) -> None:
    locator = MagicMock()
    locator.evaluate.return_value = {"tag": "BUTTON", "text": "Gratis weiterlesen"}
    page = _page_with_locator(locator)
    learned = tmp_path / "learned.txt"
    library = OverlayLibrary(files=(), learned_file=learned)
    job = _job(cookie_banner_selector="#rp-accept")
    _accept_cookies(page, job, random.Random(1), library=library)
    entries = read_selector_file(learned)
    assert "#rp-accept" in entries
    assert "button:has-text('Gratis weiterlesen')" in entries


def test_accept_cookies_auto_click_learns_only_derived_text(tmp_path: Path) -> None:
    locator = MagicMock()
    locator.evaluate.return_value = {"tag": "A", "text": "Gratis weiterlesen"}
    page = _page_with_locator(locator)
    learned = tmp_path / "learned.txt"
    library = OverlayLibrary(files=(), learned_file=learned)
    _accept_cookies(page, _job(), random.Random(1), library=library)
    assert read_selector_file(learned) == ["a:has-text('Gratis weiterlesen')"]


def test_accept_cookies_does_not_persist_builtin_texts_again(tmp_path: Path) -> None:
    # "Weiter mit Werbung" is already a built-in -> nothing to learn, file stays absent
    locator = MagicMock()
    locator.evaluate.return_value = {"tag": "A", "text": "Weiter mit Werbung"}
    page = _page_with_locator(locator)
    learned = tmp_path / "learned.txt"
    library = OverlayLibrary(files=(), learned_file=learned)
    _accept_cookies(page, _job(), random.Random(1), library=library)
    assert read_selector_file(learned) == []


def test_accept_cookies_without_library_keeps_plain_builtin_behavior(tmp_path: Path) -> None:
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1))  # no library -> builtin list, no learning
    used = page.frames[0].locator.call_args[0][0]
    assert used.startswith(", ".join(_ACCEPT_ALL_SELECTORS) + ", ")
    locator.click.assert_called_once()
    locator.evaluate.assert_not_called()


def test_accept_cookies_appends_shadow_piercing_variants(tmp_path: Path) -> None:
    lib_file = _write(tmp_path / "lib.txt", ["#consentAccept"])
    library = OverlayLibrary(files=(lib_file,), learned_file=tmp_path / "learned.txt")
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1), library=library)
    used = page.frames[0].locator.call_args[0][0]
    # library entry present, plus its piercing variant for shadow-DOM hosts
    assert "#consentAccept" in used
    assert "#consentAccept :is(button, a, [role='button']" in used


def test_accept_cookies_uses_library_selectors(tmp_path: Path) -> None:
    lib_file = _write(tmp_path / "lib.txt", ["button:has-text('GanzNeu')"])
    library = OverlayLibrary(files=(lib_file,), learned_file=tmp_path / "learned.txt")
    locator = MagicMock()
    page = _page_with_locator(locator)
    _accept_cookies(page, _job(), random.Random(1), library=library)
    used = page.frames[0].locator.call_args[0][0]
    assert "button:has-text('GanzNeu')" in used
    assert "Akzeptieren und weiter" in used  # builtins are always included


def test_packaged_library_contains_b43_welt_promo_and_generic_modal_close() -> None:
    # B-43: the packaged selector library ships the welt.de promo overlay dismissal plus
    # generic modal/newsletter close patterns (site-agnostic, applied on every job)
    path = packaged_library_path()
    assert path is not None
    selectors = read_selector_file(path)
    assert "div.q-container-widgetBigOverlayWelt button:has-text('Nein, danke')" in selectors
    assert any("q-container-widgetBigOverlayWelt" in s and "close" in s for s in selectors)
    assert any("modal" in s and "close" in s for s in selectors)
    assert any("role='dialog'" in s for s in selectors)

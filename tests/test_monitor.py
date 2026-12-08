from __future__ import annotations

import os
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from pydantic import ValidationError

import pagerunner.executor.steps.monitor as monitor_mod
from pagerunner.executor.steps.monitor import _diff_line_count, run_monitor
from pagerunner.models.job import Job


class FakeLocator:
    def __init__(self, text: str = "", wait_ok: bool = False) -> None:
        self._text = text
        self._wait_ok = wait_ok

    def filter(self, **kwargs: Any) -> FakeLocator:
        return self

    @property
    def first(self) -> FakeLocator:
        return self

    def wait_for(self, **kwargs: Any) -> None:
        if not self._wait_ok:
            raise PlaywrightTimeoutError("not visible")

    def inner_text(self, timeout: int | None = None) -> str:
        return self._text

    def inner_html(self, timeout: int | None = None) -> str:
        return f"<div>{self._text}</div>"


class FakePage:
    def __init__(self, text: str, url: str = "http://127.0.0.1:8765/news.html") -> None:
        self.url = url
        self._text = text
        self._locator = FakeLocator(text, wait_ok=True)
        self.frames = [self]

    def goto(self, url: str, **kwargs: Any) -> Any:
        self.url = url
        return SimpleNamespace(status=200)

    def locator(self, selector: str) -> FakeLocator:
        return self._locator

    def inner_text(self, selector: str, timeout: int | None = None) -> str:
        return self._text


def _job(tmp_path: Path, **overrides: Any) -> Job:
    raw: dict[str, Any] = {
        "job_id": "mon-1",
        "type": "monitor",
        "url": "http://127.0.0.1:8765/news.html",
    }
    raw.update(overrides)
    return Job.model_validate(raw)


def _run(text: str, tmp_path: Path, state: Path, **overrides: Any) -> dict[str, Any]:
    page: Any = FakePage(text)
    return run_monitor(page, _job(tmp_path, **overrides), None, random.Random(1), state)  # type: ignore[arg-type]


@pytest.fixture(autouse=True)
def _no_motion_no_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    # keep the unit tests hermetic: no human motion, no cookie-banner clicking
    monkeypatch.setattr(monitor_mod, "humanize_motion", lambda page, rng: None)
    monkeypatch.setattr(monitor_mod, "_accept_cookies", lambda *a, **k: None)


def test_first_run_creates_baseline_and_reports_unchanged(tmp_path: Path) -> None:
    page: Any = FakePage("hello world\nsecond line")
    info = run_monitor(page, _job(tmp_path), None, random.Random(1), tmp_path / "state")  # type: ignore[arg-type]
    assert info["changed"] is False
    assert info["baseline_created"] is True
    assert info["chars"] == len("hello world\nsecond line")
    assert info["diff_lines"] == 0
    assert len(info["sha256"]) == 64
    # privacy: the report carries hashes/counts only, never page content
    assert set(info) == {
        "changed",
        "baseline_created",
        "watch_name",
        "what",
        "selector",
        "chars",
        "sha256",
        "baseline_sha256",
        "diff_lines",
        "baseline_path",
    }
    assert "hello" not in str(info)
    # baseline file perms: 0600, dir 0700
    bf = Path(info["baseline_path"])
    assert bf.is_file()
    assert (os.stat(bf).st_mode & 0o777) == 0o600
    assert (os.stat(bf.parent).st_mode & 0o777) == 0o700
    assert bf.read_text(encoding="utf-8") == "hello world\nsecond line"


def test_second_run_same_content_reports_unchanged(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _run("same content", tmp_path, state)
    info = _run("same content", tmp_path, state)
    assert info["changed"] is False
    assert info["baseline_created"] is False
    assert info["sha256"] == info["baseline_sha256"]


def test_changed_content_reports_diff(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _run("line a\nline b\nline c", tmp_path, state)
    info = _run("line a\nline X\nline c\nline d", tmp_path, state)
    assert info["changed"] is True
    assert info["baseline_created"] is False
    assert info["sha256"] != info["baseline_sha256"]
    assert info["diff_lines"] == 2  # line X replaced + line d added


def test_reset_baseline_recreates(tmp_path: Path) -> None:
    state = tmp_path / "state"
    _run("v1", tmp_path, state)
    info = _run("v2", tmp_path, state, reset_baseline=True)
    assert info["changed"] is False
    assert info["baseline_created"] is True
    assert info["baseline_sha256"] == info["sha256"]


def test_watch_selector_reads_subtree(tmp_path: Path) -> None:
    page: Any = FakePage("full page text")
    job = _job(tmp_path, watch_selector="#price", watch_what="html")
    info = run_monitor(page, job, None, random.Random(1), tmp_path / "state")  # type: ignore[arg-type]
    assert info["selector"] == "#price"
    assert info["what"] == "html"
    assert info["baseline_path"].endswith("mon-1.html.txt")
    assert Path(info["baseline_path"]).read_text(encoding="utf-8") == "<div>full page text</div>"


def test_diff_line_count() -> None:
    assert _diff_line_count("a\nb", "a\nb") == 0
    assert _diff_line_count("a\nb", "a\nc") == 1
    assert _diff_line_count("a", "a\nb\nc") == 2


def test_monitor_model_validation() -> None:
    Job.model_validate({"job_id": "m1", "type": "monitor", "url": "https://example.com"})
    with pytest.raises(ValidationError, match="monitor jobs must not define"):
        Job.model_validate(
            {
                "job_id": "m2",
                "type": "monitor",
                "url": "https://example.com",
                "steps": [{"action": "goto", "url": "https://example.com"}],
            }
        )
    with pytest.raises(ValidationError, match="auth block must define"):
        Job.model_validate(
            {
                "job_id": "m3",
                "type": "monitor",
                "url": "https://example.com",
                "auth": {
                    "password_selector": "#pw",
                    "submit_selector": "#go",
                },
            }
        )


def test_watch_name_shares_baseline_across_fresh_job_ids(tmp_path: Path) -> None:
    # production path: every poll enqueues a FRESH job_id (intake 409 on duplicates) —
    # the baseline must key on watch_name, not job_id, or every run would create a
    # new baseline (seen live: --job-file re-run was deduped via processed.json)
    state = tmp_path / "state"
    _run("v1", tmp_path, state, job_id="poll-0001", watch_name="prices")
    info = _run("v1", tmp_path, state, job_id="poll-0002", watch_name="prices")
    assert info["baseline_created"] is False
    assert info["changed"] is False
    assert info["watch_name"] == "prices"
    assert info["baseline_path"].endswith("prices.text.txt")
    info2 = _run("v2", tmp_path, state, job_id="poll-0003", watch_name="prices")
    assert info2["changed"] is True
    assert info2["baseline_created"] is False

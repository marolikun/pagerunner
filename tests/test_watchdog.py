from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Error as PlaywrightError

import pagerunner.runner as runner_module
from pagerunner.config import Settings
from pagerunner.executor.browser import (
    BrowserSession,
    _child_pids,
    _is_browser_process,
    kill_browser_children,
)
from pagerunner.runner import _Watchdog, run_job
from pagerunner.session.profile import ProfileStore

# --- procfs helpers (fake /proc tree, no real processes touched) ---


def _fake_proc(tmp_path: Path, children: dict[int, tuple[int, bytes]]) -> Path:
    """children: pid -> (ppid, cmdline bytes)."""
    root = tmp_path / "proc"
    root.mkdir()
    for pid, (ppid, cmdline) in children.items():
        d = root / str(pid)
        d.mkdir()
        (d / "stat").write_text(f"{pid} (proc{ppid}) S {ppid} {pid} 0\n", encoding="utf-8")
        (d / "cmdline").write_bytes(cmdline)
    return root


def test_child_pids_and_browser_filter(tmp_path: Path) -> None:
    me = os.getpid()
    root = _fake_proc(
        tmp_path,
        {
            1001: (me, b"/opt/chrome/chrome --flag\0"),
            1002: (me, b"/usr/bin/python3 -c pass\0"),
            1003: (999999, b"/opt/chrome/chrome\0"),  # not our child
            1004: (me, b"/usr/bin/node /root/.cache/ms-playwright/driver/package/cli.js\0"),
        },
    )
    assert sorted(_child_pids(me, str(root))) == [1001, 1002, 1004]
    assert _is_browser_process(1001, str(root)) is True
    assert _is_browser_process(1002, str(root)) is False
    # B-60: the playwright driver (node) must be killed too, else the sync API hangs
    assert _is_browser_process(1004, str(root)) is True


def test_kill_browser_children_only_signals_browser_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = os.getpid()
    root = _fake_proc(
        tmp_path,
        {
            2001: (me, b"/opt/chrome/chrome\0"),
            2002: (me, b"/bin/sh\0"),
            2003: (1, b"/opt/chrome/chrome\0"),
        },
    )
    signalled: list[int] = []
    monkeypatch.setattr(os, "kill", lambda pid, sig: signalled.append(pid))
    killed = kill_browser_children(str(root))
    assert signalled == [2001]
    assert killed == 1


# --- _Watchdog ---


class _FakeSession:
    def __init__(self) -> None:
        self.kill_calls = 0

    def kill(self) -> int:
        self.kill_calls += 1
        return 3


def test_watchdog_fires_and_kills() -> None:
    session = _FakeSession()
    wd = _Watchdog(session, 0.05)  # type: ignore[arg-type]
    wd.start()
    assert wd.fired.wait(timeout=2.0)
    assert session.kill_calls == 1
    wd.cancel()


def test_watchdog_cancel_does_not_fire() -> None:
    session = _FakeSession()
    wd = _Watchdog(session, 60.0)  # type: ignore[arg-type]
    wd.start()
    wd.cancel()
    time.sleep(0.1)
    assert not wd.fired.is_set()
    assert session.kill_calls == 0


# --- runner integration: watchdog converts a wedged call into taxonomy `timeout` ---


class _StubPage:
    url = "https://example.com/done"

    def screenshot(self, **kwargs: Any) -> None:
        raise PlaywrightError("Target closed")


class _StubSession:
    def __init__(self) -> None:
        self.page = _StubPage()
        self.killed = 0
        self.closed = False

    def kill(self) -> int:
        self.killed += 1
        return 1

    def close(self) -> None:
        self.closed = True


def _job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "wd-1",
        "type": "form_submit",
        "url": "https://example.com/form",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#go",
        "success_text": "ok",
        "timeout_s": 10,
    }
    raw.update(overrides)
    return raw


def _install_stub_session(monkeypatch: pytest.MonkeyPatch, session: Any) -> None:
    monkeypatch.setattr(
        BrowserSession,
        "launch",
        classmethod(lambda cls, settings, viewport=None, record_video=False, **_kw: session),
    )


def test_watchdog_fired_maps_to_timeout(
    settings: Settings,
    store: ProfileStore,
    rng: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _StubSession()
    _install_stub_session(monkeypatch, session)
    # deadline = timeout_s + grace; make it fire almost immediately
    monkeypatch.setattr(runner_module, "_WATCHDOG_GRACE_S", -9.9)

    def wedged(*args: Any, **kwargs: Any) -> None:
        time.sleep(0.5)  # watchdog fires during this
        raise PlaywrightError("Target page, context or browser has been closed")

    monkeypatch.setattr(runner_module, "run_form_submit", wedged)
    result = run_job(_job(), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "timeout"
    assert "watchdog" in result.error.message
    assert session.killed >= 1  # run_job retries `timeout` once -> watchdog may fire twice
    assert session.closed is True


def test_no_watchdog_fire_on_normal_run(
    settings: Settings,
    store: ProfileStore,
    rng: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _StubSession()
    _install_stub_session(monkeypatch, session)

    def ok(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(runner_module, "run_form_submit", ok)

    def fake_screenshot(
        page: Any, settings: Settings, job: Any, mask: Any, timeout_ms: float | None = None
    ) -> str:
        path = settings.artifact_dir / "wd-1.png"
        settings.artifact_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"png")
        return str(path)

    monkeypatch.setattr(runner_module, "_capture_screenshot", fake_screenshot)
    result = run_job(_job(), settings, store=store, rng=rng)
    assert result.status == "success"
    assert session.killed == 0
    assert session.closed is True


# --- B-42: error path must fail fast (bounded screenshot), keep details on watchdog remap ---


def test_capture_screenshot_passes_timeout_to_playwright(
    settings: Settings, tmp_path: Path
) -> None:
    from pagerunner.errors import JobRejected  # noqa: F401  (keep imports local-free)
    from pagerunner.models.job import Job
    from pagerunner.runner import _capture_screenshot

    recorded: dict[str, Any] = {}

    class _RecPage:
        def locator(self, selector: str) -> Any:
            raise AssertionError("no mask expected")

        def screenshot(self, **kwargs: Any) -> None:
            recorded.update(kwargs)
            Path(kwargs["path"]).write_bytes(b"img")

    job = Job.model_validate(_job())
    path = _capture_screenshot(_RecPage(), settings, job, timeout_ms=1234)  # type: ignore[arg-type]
    assert recorded["timeout"] == 1234
    assert Path(path).is_file()
    # without timeout_ms no timeout kwarg is sent (success path default unchanged semantics)
    recorded.clear()
    _capture_screenshot(_RecPage(), settings, job)  # type: ignore[arg-type]
    assert "timeout" not in recorded


def test_error_path_screenshot_is_bounded_and_suppressed(
    settings: Settings,
    store: ProfileStore,
    rng: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pagerunner.errors import SelectorNotFound

    shot_calls: list[dict[str, Any]] = []

    class _HangPage:
        url = "https://example.com/form"

        def screenshot(self, **kwargs: Any) -> None:
            shot_calls.append(kwargs)
            raise PlaywrightError("Target closed")  # wedged browser: screenshot never returns

    class _HangSession:
        def __init__(self) -> None:
            self.page = _HangPage()

        def kill(self) -> int:
            return 0

        def close(self) -> None:
            return None

    _install_stub_session(monkeypatch, _HangSession())

    def failing(*args: Any, **kwargs: Any) -> None:
        raise SelectorNotFound("step click: selector not found: #nope")

    monkeypatch.setattr(runner_module, "run_form_submit", failing)
    start = time.monotonic()
    result = run_job(_job(timeout_s=10), settings, store=store, rng=rng)
    elapsed = time.monotonic() - start
    # fail-fast: the original taxonomy stays primary, no watchdog detour
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "selector_not_found"
    assert elapsed < 5  # would be timeout_s+grace (~40s) if the error screenshot hung
    # the error-path screenshot was attempted with the bounded timeout and then suppressed
    assert shot_calls and shot_calls[0]["timeout"] == runner_module._ERROR_SCREENSHOT_TIMEOUT_MS


def test_watchdog_remap_keeps_details_and_original_taxonomy(
    settings: Settings,
    store: ProfileStore,
    rng: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pagerunner.errors import SelectorNotFound

    session = _StubSession()
    _install_stub_session(monkeypatch, session)
    monkeypatch.setattr(runner_module, "_WATCHDOG_GRACE_S", -9.9)  # fire almost immediately

    def wedged(*args: Any, **kwargs: Any) -> None:
        time.sleep(0.5)  # watchdog fires during this
        raise SelectorNotFound("step 3: nope", details={"extracts": [{"step": 3, "what": "text"}]})

    monkeypatch.setattr(runner_module, "run_form_submit", wedged)
    result = run_job(_job(), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "timeout"  # watchdog kill -> timeout (retry semantics kept)
    assert "watchdog" in result.error.message
    # B-42: evidence must survive the remap
    assert result.error.details.get("original_taxonomy") == "selector_not_found"
    assert result.error.details.get("extracts") == [{"step": 3, "what": "text"}]


def test_chromium_args_no_sandbox_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    from pagerunner.executor.browser import _chromium_extra_args

    monkeypatch.delenv("PAGERUNNER_CHROMIUM_NO_SANDBOX", raising=False)
    assert "--no-sandbox" not in _chromium_extra_args()
    assert "--disable-dev-shm-usage" in _chromium_extra_args()  # B-60: tiny /dev/shm on CI runners
    monkeypatch.setenv("PAGERUNNER_CHROMIUM_NO_SANDBOX", "1")
    assert "--no-sandbox" in _chromium_extra_args()

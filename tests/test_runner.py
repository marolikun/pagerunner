from __future__ import annotations

import random
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import Settings
from pagerunner.errors import SelectorNotFound, StageBRequired
from pagerunner.runner import _failure_result, run_job
from pagerunner.session.profile import ProfileStore


def _job(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "job_id": "unit-0001",
        "type": "form_submit",
        "url": "http://127.0.0.1:1/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "ok",
        "timeout_s": 10,
    }
    raw.update(overrides)
    return raw


def test_stage_c_job_is_rejected_without_browser(settings: Settings, rng: random.Random) -> None:
    raw = _job()
    raw["fields"] = [{"selector": "#pw", "value_ref": "password"}]
    result = run_job(raw, settings, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "job_rejected"
    assert result.screenshot is None


def test_browser_launch_failure_returns_failed_result_not_crash(
    settings: Settings, store: ProfileStore, rng: random.Random, tmp_path: Path
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory", encoding="utf-8")
    broken_settings = Settings(
        profile_dir=blocker,
        artifact_dir=tmp_path / "artifacts",
        headless=True,
        job_timeout_s=10,
    )
    result = run_job(_job(), broken_settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "runner_error"


def test_failure_result_carries_screenshot_from_details() -> None:
    error = SelectorNotFound("missing", details={"screenshot": "/tmp/shot.png"})
    result = _failure_result("j-1", error, datetime.now(UTC))
    assert result.status == "failed"
    assert result.screenshot == "/tmp/shot.png"
    assert result.error is not None
    assert result.error.screenshot == "/tmp/shot.png"


def test_failure_result_maps_stage_b_taxonomies() -> None:
    result = _failure_result("j-2", StageBRequired("captcha"), datetime.now(UTC))
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "stage_b_required"


def test_screenshot_job_dispatches_to_run_screenshot(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, store: ProfileStore, rng: random.Random
) -> None:
    import types

    import pagerunner.runner as runner_mod

    calls: dict[str, str] = {}

    class _FakeSession:
        def __init__(self) -> None:
            self.page = types.SimpleNamespace(
                url="https://example.com/", screenshot=lambda **kwargs: None
            )

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        runner_mod.BrowserSession,
        "launch",
        classmethod(lambda cls, s, viewport=None, record_video=False, **_kw: _FakeSession()),
    )

    def _fake_run_screenshot(
        page: object,
        job: object,
        store: object,
        rng: object,
        library: object = None,
        botwalls: object = None,
    ) -> None:
        calls["job_id"] = job.job_id  # type: ignore[attr-defined]

    monkeypatch.setattr(runner_mod, "run_screenshot", _fake_run_screenshot)

    def _no_form_submit(*args: object, **kwargs: object) -> None:
        raise AssertionError("must not run form_submit for a screenshot job")

    monkeypatch.setattr(runner_mod, "run_form_submit", _no_form_submit)

    raw = {
        "job_id": "shot-unit",
        "type": "screenshot",
        "url": "https://example.com",
        "timeout_s": 10,
    }
    result = run_job(raw, settings, store=store, rng=rng)
    assert calls.get("job_id") == "shot-unit"
    assert result.status == "success"
    assert result.final_url == "https://example.com/"


def test_capture_screenshot_uses_job_options(settings: Settings) -> None:
    import pagerunner.runner as runner_mod
    from pagerunner.models.job import Job

    captured: dict[str, object] = {}

    class _Page:
        def screenshot(self, **kwargs: object) -> None:
            captured.update(kwargs)

        def locator(self, selector: str) -> object:
            return object()

    job = Job.model_validate(
        {
            "job_id": "opt-1",
            "type": "screenshot",
            "url": "https://example.com",
            "full_page": False,
            "image_format": "jpeg",
            "image_quality": 55,
        }
    )
    path = runner_mod._capture_screenshot(_Page(), settings, job)  # type: ignore[arg-type]
    assert path.endswith("opt-1.jpg")
    assert captured["full_page"] is False
    assert captured["type"] == "jpeg"
    assert captured["quality"] == 55


def test_launch_receives_job_viewport(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    import pagerunner.runner as runner_mod

    seen: dict[str, object] = {}

    class _FakeSession:
        def __init__(self) -> None:
            import types

            self.page = types.SimpleNamespace(
                url="https://example.com/", screenshot=lambda **k: None
            )

        def close(self) -> None:
            pass

    def _fake_launch(
        cls: type,
        s: Settings,
        viewport: object = None,
        record_video: bool = False,
        profile_subdir: str = "chromium",
    ) -> _FakeSession:
        seen["viewport"] = viewport
        return _FakeSession()

    monkeypatch.setattr(runner_mod.BrowserSession, "launch", classmethod(_fake_launch))
    monkeypatch.setattr(
        runner_mod,
        "run_screenshot",
        lambda page, job, store, rng, library=None, botwalls=None: None,
    )
    raw = {
        "job_id": "vp-unit",
        "type": "screenshot",
        "url": "https://example.com",
        "viewport_width": 640,
        "viewport_height": 400,
        "timeout_s": 10,
    }
    result = run_job(raw, settings, store=None, rng=random.Random(1))
    assert seen["viewport"] == {"width": 640, "height": 400}
    assert result.status == "success"


def test_report_url_strips_query_string_but_keeps_path() -> None:
    from pagerunner.runner import _report_url

    assert (
        _report_url("http://127.0.0.1:8765/success.html?name=Markus&email=a%40b.de")
        == "http://127.0.0.1:8765/success.html"
    )
    assert (
        _report_url("https://rp-online.de/politik?x=1#frag") == "https://rp-online.de/politik#frag"
    )
    assert _report_url("https://example.com/") == "https://example.com/"
    assert _report_url(None) is None


# --- B-35: screenshot_selector clips the evidence screenshot to an element ---


def _b35_job(**overrides: Any) -> Any:
    from pagerunner.models.job import Job

    raw: dict[str, Any] = {
        "job_id": "el-1",
        "type": "screenshot",
        "url": "https://example.com",
    }
    raw.update(overrides)
    return Job.model_validate(raw)


def test_capture_screenshot_element_selector_clips(settings: Settings) -> None:
    import pagerunner.runner as runner_mod

    calls: dict[str, Any] = {}

    class _Loc:
        def filter(self, **kwargs: Any) -> _Loc:
            calls["filter"] = kwargs
            return self

        @property
        def first(self) -> _Loc:
            return self

        def screenshot(self, **kwargs: Any) -> None:
            calls["element"] = kwargs
            Path(kwargs["path"]).write_bytes(b"el")

    class _Page:
        def locator(self, selector: str) -> _Loc:
            calls["selector"] = selector
            return _Loc()

        def screenshot(self, **kwargs: Any) -> None:
            calls["page"] = kwargs

    job = _b35_job(screenshot_selector="#confirm", image_format="jpeg", image_quality=40)
    path = runner_mod._capture_screenshot(_Page(), settings, job, timeout_ms=30_000)  # type: ignore[arg-type]
    assert path.endswith("el-1.jpg")
    assert Path(path).read_bytes() == b"el"
    assert calls["selector"] == "#confirm"
    assert calls["filter"] == {"visible": True}
    assert calls["element"]["path"] == path
    # element wait is capped (B-35), format kwargs ride along, full_page does not apply
    assert calls["element"]["timeout"] == 10_000
    assert calls["element"]["type"] == "jpeg"
    assert calls["element"]["quality"] == 40
    assert "full_page" not in calls["element"]
    assert "page" not in calls  # no fallback when the element shot succeeds


def test_capture_screenshot_element_falls_back_to_page_on_failure(settings: Settings) -> None:
    from playwright.sync_api import Error as PlaywrightError

    import pagerunner.runner as runner_mod

    calls: dict[str, Any] = {}

    class _Loc:
        def filter(self, **kwargs: Any) -> _Loc:
            return self

        @property
        def first(self) -> _Loc:
            return self

        def screenshot(self, **kwargs: Any) -> None:
            raise PlaywrightError("element is not visible")

    class _Page:
        def locator(self, selector: str) -> _Loc:
            return _Loc()

        def screenshot(self, **kwargs: Any) -> None:
            calls["page"] = kwargs
            Path(kwargs["path"]).write_bytes(b"page")

    job = _b35_job(screenshot_selector="#missing", full_page=True)
    path = runner_mod._capture_screenshot(_Page(), settings, job)  # type: ignore[arg-type]
    assert "page" in calls  # fell back to the page screenshot
    assert calls["page"]["full_page"] is True
    assert Path(path).read_bytes() == b"page"


def test_capture_screenshot_element_passes_mask(settings: Settings) -> None:
    import pagerunner.runner as runner_mod

    calls: dict[str, Any] = {}

    class _Loc:
        def filter(self, **kwargs: Any) -> _Loc:
            return self

        @property
        def first(self) -> _Loc:
            return self

        def screenshot(self, **kwargs: Any) -> None:
            calls["element"] = kwargs
            Path(kwargs["path"]).write_bytes(b"el")

    class _Page:
        def locator(self, selector: str) -> _Loc:
            calls.setdefault("locators", []).append(selector)
            return _Loc()

        def screenshot(self, **kwargs: Any) -> None:
            calls["page"] = kwargs

    job = _b35_job(screenshot_selector="#confirm")
    runner_mod._capture_screenshot(_Page(), settings, job, mask_selectors=["#pw"])  # type: ignore[arg-type]
    assert calls["element"]["mask_color"] == "#000000"
    assert len(calls["element"]["mask"]) == 1
    assert calls["locators"] == ["#pw", "#confirm"]  # mask locator first, then the element
    assert "page" not in calls


# --- B-50 L1: record_video produces a 0600 webm artifact and Result.video ---


def _video_stub_session(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    tmp_webm: Path,
    *,
    path_raises: bool = False,
) -> None:
    import pagerunner.runner as runner_mod

    class _FakeVideo:
        def path(self) -> str:
            if path_raises:
                raise RuntimeError("Event loop is closed!")  # real post-stop failure mode
            return str(tmp_webm)

    class _FakePage:
        url = "https://example.com/"
        video = _FakeVideo()

        def screenshot(self, **kwargs: object) -> None:
            path = kwargs["path"]
            assert isinstance(path, str)
            Path(path).write_bytes(b"jpg")

        def locator(self, selector: str) -> object:
            return object()

    class _FakeSession:
        def __init__(self) -> None:
            self.page = _FakePage()
            self.closed = False

        def close(self) -> None:
            # Playwright finalizes the video file on context close (into record_video_dir)
            tmp_webm.parent.mkdir(parents=True, exist_ok=True)
            tmp_webm.write_bytes(b"webm-bytes")
            self.closed = True

        def kill(self) -> int:
            return 0

    monkeypatch.setattr(
        runner_mod.BrowserSession,
        "launch",
        classmethod(lambda cls, s, viewport=None, record_video=False, **_kw: _FakeSession()),
    )
    monkeypatch.setattr(runner_mod, "run_form_submit", lambda *a, **k: None)


def test_record_video_success_result_carries_webm_artifact(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import os
    import stat

    tmp_webm = settings.artifact_dir / ".video-tmp" / "raw.webm"
    _video_stub_session(monkeypatch, settings, tmp_webm)
    raw = _job(job_id="vid-0001", record_video=True)
    result = run_job(raw, settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.video is not None
    assert result.video.endswith("vid-0001.webm")
    video_path = Path(result.video)
    assert video_path.is_file()
    assert video_path.read_bytes() == b"webm-bytes"
    assert stat.S_IMODE(os.stat(video_path).st_mode) == 0o600
    assert not tmp_webm.exists()  # moved into artifacts


def test_record_video_off_by_default(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tmp_webm = settings.artifact_dir / ".video-tmp" / "raw.webm"
    _video_stub_session(monkeypatch, settings, tmp_webm)
    result = run_job(_job(job_id="vid-0002"), settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.video is None


def test_record_video_rides_in_details_on_failure(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import pagerunner.runner as runner_mod
    from pagerunner.errors import SelectorNotFound

    tmp_webm = settings.artifact_dir / ".video-tmp" / "raw.webm"
    _video_stub_session(monkeypatch, settings, tmp_webm)

    def boom(*a: object, **k: object) -> None:
        raise SelectorNotFound("nope")

    monkeypatch.setattr(runner_mod, "run_form_submit", boom)
    result = run_job(_job(job_id="vid-0003", record_video=True), settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.details.get("video", "").endswith("vid-0003.webm")


def test_record_video_falls_back_to_glob_when_path_raises(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    tmp_webm = settings.artifact_dir / ".video-tmp" / "page@deadbeef.webm"
    _video_stub_session(monkeypatch, settings, tmp_webm, path_raises=True)
    result = run_job(_job(job_id="vid-0004", record_video=True), settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.video is not None and result.video.endswith("vid-0004.webm")
    assert Path(result.video).read_bytes() == b"webm-bytes"
    assert not tmp_webm.exists()  # moved out of the record dir


def test_capture_screenshot_file_and_dir_are_owner_only(settings: Settings) -> None:
    # B-66: evidence screenshot must be 0600 and artifact_dir 0700 (was 0664 before)
    import os

    import pagerunner.runner as runner_mod
    from pagerunner.models.job import Job

    class _Page:
        def screenshot(self, **kwargs: object) -> None:
            Path(str(kwargs["path"])).write_bytes(b"png")  # fake playwright write

        def locator(self, selector: str) -> object:
            return object()

    job = Job.model_validate(
        {"job_id": "perm-1", "type": "screenshot", "url": "https://example.com"}
    )
    path = runner_mod._capture_screenshot(_Page(), settings, job)  # type: ignore[arg-type]
    assert (os.stat(path).st_mode & 0o777) == 0o600
    assert (os.stat(settings.artifact_dir).st_mode & 0o777) == 0o700


def test_failure_result_carries_job_type_b67() -> None:
    # B-67: list_pagerunner_jobs reads payload["type"] — results must carry the job type
    # (success path sets type=job.type in run_job; failure path via _failure_result)
    import pagerunner.runner as runner_mod
    from pagerunner.errors import SelectorNotFound

    result = runner_mod._failure_result(
        "j-1", SelectorNotFound("nope"), datetime.now(UTC), job_type="browse"
    )
    assert result.type == "browse"
    assert result.status == "failed"
    # old cached results without the field still validate (optional, default None)
    from pagerunner.models.result import Result

    old = Result.model_validate(
        {
            "job_id": "old",
            "status": "success",
            "started_at": "2026-12-08T00:00:00Z",
            "finished_at": "2026-12-08T00:00:01Z",
        }
    )
    assert old.type is None

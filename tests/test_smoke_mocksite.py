from __future__ import annotations

import random
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import Settings
from pagerunner.runner import run_job
from pagerunner.session.credentials import CredentialStore
from pagerunner.session.profile import ProfileStore

MOCKSITE_DIR = Path(__file__).resolve().parent.parent / "mocksite"

pytestmark = pytest.mark.integration


def _job(base: str, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "job_id": "smoke-0001",
        "type": "form_submit",
        "url": f"{base}/index.html",
        "cookie_banner_selector": "#cookie-accept",
        "fields": [
            {"selector": "#name", "value_ref": "name"},
            {"selector": "#email", "value_ref": "email"},
            {"selector": "#message", "value_ref": "message"},
        ],
        "submit_selector": "#submit",
        "success_text": "Vielen Dank",
    }
    job.update(overrides)
    return job


def test_form_submit_success(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(_job(mocksite_base), settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_broken_selector_reports_selector_not_found(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(
        _job(mocksite_base, url=f"{mocksite_base}/broken.html", job_id="smoke-broken"),
        settings,
        store=store,
        rng=rng,
    )
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "selector_not_found"
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_unsolvable_captcha_reports_stage_b_required(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _job(
        mocksite_base,
        url=f"{mocksite_base}/captcha.html",
        job_id="smoke-captcha",
        captcha={
            "selector": "#captcha-box",
            "kind": "checkbox",
            "challenge_selector": "#captcha-challenge",
        },
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "stage_b_required"


def test_login_flow_success(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    credentials = CredentialStore(settings.credentials_store)
    credentials.set("mock_admin", "mock-user", "mock-pass-123")
    job = _job(
        mocksite_base,
        job_id="smoke-login",
        url=f"{mocksite_base}/login.html",
        fields=[],
        submit_selector=None,
        auth={
            "credential_ref": "mock_admin",
            "username_selector": "#username",
            "password_selector": "#password",
            "submit_selector": "#login-submit",
            "success_url_contains": "dashboard.html",
            "mask_selectors": ["#password"],
        },
        success_text="Dashboard",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def _browse_job(base: str, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "job_id": "smoke-browse",
        "type": "browse",
        "url": f"{base}/news.html",
        "steps": [
            {"action": "click", "selector": "#link-krefeld"},
            {"action": "fill", "selector": "#search", "value_ref": "message"},
            {"action": "click", "selector": "#search-submit"},
            {"action": "wait_for_selector", "selector": "#headline"},
            {"action": "wait_for_text", "text": "Krefeld"},
            {"action": "screenshot"},
        ],
        "success_text": "Artikel",
        # B-60: headful chromium under xvfb is slow on shared GH runners (run 47995729412 failed
        # with "no success criterion met within 45s") — 80s leaves headroom, and the watchdog
        # still fires at 110s, before the 120s pytest-timeout cap (incl. driver kill, #120)
        "timeout_s": 80,
    }
    job.update(overrides)
    return job


def test_browse_navigation_chain_success(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(_browse_job(mocksite_base), settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.final_url is not None and "article.html" in result.final_url
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_browse_broken_step_selector_reports_selector_not_found(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-broken",
        steps=[{"action": "click", "selector": "#does-not-exist"}],
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "selector_not_found"
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_browse_with_auth_login_success(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    credentials = CredentialStore(settings.credentials_store)
    credentials.set("mock_admin", "mock-user", "mock-pass-123")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-auth",
        url=f"{mocksite_base}/login.html",
        steps=[
            {"action": "wait_for_selector", "selector": "#login-submit"},
            {"action": "screenshot"},
        ],
        auth={
            "credential_ref": "mock_admin",
            "username_selector": "#username",
            "password_selector": "#password",
            "submit_selector": "#login-submit",
            "success_url_contains": "dashboard.html",
            "mask_selectors": ["#password"],
        },
        success_text="Dashboard",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_form_submit_with_site_profile_host_specific_value(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    from pagerunner.session.site_profiles import SiteProfileStore

    site_profiles = SiteProfileStore(settings.profile_dir)
    site_profiles.set_mapping("arbeit", "default", "name", "name")
    site_profiles.set_mapping("arbeit", "localhost", "name", "name_work")
    # success.html echoes the submitted GET params into the DOM, so the success text
    # proves WHICH vault value was used per host
    base_local = mocksite_base.replace("127.0.0.1", "localhost")
    result_local = run_job(
        _job(base_local, job_id="smoke-prof-local", profile="arbeit", success_text="Erika Arbeit"),
        settings,
        store=store,
        rng=rng,
    )
    assert result_local.status == "success", result_local.error
    result_ip = run_job(
        _job(
            mocksite_base, job_id="smoke-prof-ip", profile="arbeit", success_text="Erika Musterfrau"
        ),
        settings,
        store=store,
        rng=rng,
    )
    assert result_ip.status == "success", result_ip.error


def test_job_with_unknown_site_profile_fails_cleanly(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(
        _job(mocksite_base, job_id="smoke-prof-unknown", profile="gibtsnicht"),
        settings,
        store=store,
        rng=rng,
    )
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "profile_value_missing"


def test_form_submit_with_select_radio_date_fields(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _job(
        mocksite_base,
        job_id="smoke-actions",
        fields=[
            {"selector": "#name", "value_ref": "name", "action": "fill"},
            {"selector": "#email", "value_ref": "email", "action": "fill"},
            {"selector": "#message", "value_ref": "message", "action": "fill"},
            {"selector": "#country", "value_ref": "country", "action": "select"},  # label match
            {"selector": "#contact-mail", "action": "radio"},
            {"selector": "#birthdate", "value_ref": "birthdate", "action": "date"},
        ],
        # success.html echoes submitted GET params; the birthdate only appears when the
        # date field was actually filled
        success_text="1990-01-01",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success", result.error
    assert result.screenshot is not None


def test_browse_extract_step_returns_text_readback(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-extract",
        # lands on krefeld.html — its h1 is "Rubrik Krefeld", NOT "Artikel" (article.html);
        # the inherited default success_text made _verify_success spin the full timeout
        success_text="Krefeld",
        steps=[
            {"action": "click", "selector": "#link-krefeld"},
            {"action": "wait_for_selector", "selector": "#search"},
            {"action": "extract", "what": "text", "max_chars": 4000},
            {"action": "extract", "what": "html", "selector": "#search", "max_chars": 2000},
        ],
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success", result.error
    assert result.details is not None and "extracts" in result.details
    extracts = result.details["extracts"]
    assert len(extracts) == 2
    assert extracts[0]["what"] == "text" and "Krefeld" in extracts[0]["preview"]
    assert extracts[1]["what"] == "html" and extracts[1]["selector"] == "#search"
    assert extracts[0]["path"] is not None and Path(extracts[0]["path"]).is_file()


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def test_browse_screenshot_selector_clips_evidence_to_element(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-element",
        screenshot_selector="#headline",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.screenshot is not None
    shot = Path(result.screenshot)
    assert shot.is_file()
    width, _height = _png_size(shot)
    assert width < 1280  # clipped to the headline element, not the 1280px viewport


def test_browse_screenshot_selector_falls_back_to_page_when_missing(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-element-missing",
        screenshot_selector="#does-not-exist",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"  # evidence fallback must not fail the job
    assert result.screenshot is not None
    shot = Path(result.screenshot)
    assert shot.is_file()
    width, _height = _png_size(shot)
    assert width == 1280  # full page/viewport screenshot as fallback


def test_browse_auth_password_only_logout_releases_session(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    credentials = CredentialStore(settings.credentials_store)
    credentials.set("mock_admin", "mock-user", "mock-pass-123")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-auth-logout",
        url=f"{mocksite_base}/login.html",
        steps=[{"action": "screenshot"}],
        auth={
            "credential_ref": "mock_admin",
            # B-52: no username_selector — password-only login
            "password_selector": "#password",
            "submit_selector": "#login-submit",
            "success_url_contains": "dashboard.html",
            "mask_selectors": ["#password"],
            # B-51: release the device session after the job
            "logout_url": "/logoff.html",
            "isolate_session": True,
        },
        success_url_contains="dashboard.html",
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    assert result.error is None
    assert result.screenshot is not None
    assert result.session_released == "true"
    # logout navigated away after the evidence screenshot
    assert result.final_url is not None and result.final_url.endswith("/logoff.html")


def test_login_against_session_blocked_page_reports_session_blocked(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    credentials = CredentialStore(settings.credentials_store)
    credentials.set("mock_admin", "mock-user", "mock-pass-123")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-session-blocked",
        url=f"{mocksite_base}/blocked.html",
        steps=[{"action": "screenshot"}],
        auth={
            "credential_ref": "mock_admin",
            "password_selector": "#password",
            "submit_selector": "#login-submit",
            "success_any_change": True,
        },
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "session_blocked"
    assert result.error.details.get("marker") == "logged in already"
    assert result.error.details.get("session_released") == "unknown"
    assert result.screenshot is not None


def test_browse_frame_steps_menu_click_and_extract(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-frames-0001",
        success_text="Ziel geladen",  # panel_target.html h1
        url=f"{mocksite_base}/frameset.html",
        steps=[
            {"action": "click", "selector": "#go", "frame": "left"},
            {"action": "wait_for_selector", "selector": "#marker", "frame": "main"},
            {"action": "extract", "what": "text", "selector": "#marker", "frame": "main"},
            {"action": "screenshot"},
        ],
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    extracts = (result.details or {}).get("extracts") or []
    assert extracts and "Ziel geladen" in extracts[0]["preview"]
    assert extracts[0]["frame"] == "main"


def test_browse_frame_steps_fill_and_submit_in_frame(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-frames-0002",
        success_text="Vielen Dank",  # shown in main frame after submit
        url=f"{mocksite_base}/frameset.html",
        steps=[
            {"action": "fill", "selector": "#name", "value_ref": "name", "frame": "main"},
            {"action": "click", "selector": "#send", "frame": "main"},
            {"action": "wait_for_text", "text": "Vielen Dank", "frame": "main"},
            {"action": "extract", "what": "text", "frame": "main", "max_chars": 200},
            {"action": "screenshot"},
        ],
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success"
    extracts = (result.details or {}).get("extracts") or []
    assert extracts and "Vielen Dank" in extracts[0]["preview"]


# --- B-62: campact-like petition flow (confirmation page has no "Vielen Dank" literal) ---


def _petition_job(base: str, **overrides: Any) -> dict[str, Any]:
    job: dict[str, Any] = {
        "job_id": "smoke-petition-0001",
        "type": "form_submit",
        "url": f"{base}/petition.html",
        "accept_cookies": False,
        "fields": [
            {"selector": "#first_name", "value_ref": "first_name"},
            {"selector": "#last_name", "value_ref": "last_name"},
            {"selector": "#email", "value_ref": "email"},
            {"selector": "#zip", "value_ref": "zip"},
        ],
        "submit_selector": "#submit",
        "timeout_s": 30,
    }
    job.update(overrides)
    return job


def test_form_submit_success_any_change(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    # confirmation page says "Jetzt fehlt nur noch ein Klick", never "Vielen Dank":
    # with only success_text="Vielen Dank" this used to burn the full timeout (B-62)
    job = _petition_job(mocksite_base, success_any_change=True)
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success", result.error
    assert "petition_done.html" in (result.final_url or "")


def test_form_submit_success_url_contains(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _petition_job(mocksite_base, success_url_contains="petition_done.html")
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "success", result.error


def test_form_submit_skip_if_text_visible_blocks_resubmit(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    # already on the confirmation page: guard must abort with already_submitted, no submit
    job = _petition_job(
        mocksite_base,
        url=f"{mocksite_base}/petition_done.html",
        skip_if_text_visible="Jetzt fehlt nur noch ein Klick",
        success_any_change=True,
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None and result.error.taxonomy == "already_submitted"


def test_screenshot_job_on_botwall_page_reports_bot_detection(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    # B-36: a bot-wall text page must abort cleanly with `bot_detection` (not hang or
    # selector_not_found), and the evidence screenshot must still be captured
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = {
        "job_id": "smoke-botwall-0001",
        "type": "screenshot",
        "url": f"{mocksite_base}/botwall.html",
        "timeout_s": 30,
    }
    result = run_job(job, settings, store=store, rng=rng)
    # B-36: stage-B taxonomies map to status "stage_b_required" (runner.py), not "failed"
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "bot_detection"
    assert result.error.details["bot_wall"]["kind"] == "bot_wall_text"
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_browse_job_on_captcha_frame_page_reports_captcha_unsolvable(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    # B-36 reference case (campact-verbrenner-0041): a captcha provider frame (here the
    # mock /captcha/widget.html) must abort with `captcha_unsolvable`, never retried
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = _browse_job(
        mocksite_base,
        job_id="smoke-capframe-0001",
        url=f"{mocksite_base}/captcha_frame.html",
        steps=[{"action": "wait_for_text", "text": "Petition"}],
        timeout_s=30,
    )
    result = run_job(job, settings, store=store, rng=rng)
    # B-36: stage-B taxonomies map to status "stage_b_required" (runner.py), not "failed"
    assert result.status == "stage_b_required"
    assert result.error is not None
    assert result.error.taxonomy == "captcha_unsolvable"
    assert result.error.details["bot_wall"]["kind"] == "captcha_frame"
    assert result.screenshot is not None
    assert Path(result.screenshot).is_file()


def test_browse_job_on_clean_page_is_not_flagged_as_botwall(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    # B-36 guard against false positives: a normal page mentioning nothing bot-wall-ish
    # must pass the scan (the whole browse chain succeeds)
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    result = run_job(
        _browse_job(mocksite_base, job_id="smoke-clean-0001"), settings, store=store, rng=rng
    )
    assert result.status == "success"
    assert result.error is None


def test_monitor_job_baseline_then_unchanged_then_changed(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    # B-21: first run stores the baseline, second run (same page) reports unchanged,
    # third run against a different page with the SAME job_id reports changed
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    job = {
        "job_id": "smoke-monitor-0001",
        "type": "monitor",
        "url": f"{mocksite_base}/news.html",
        "timeout_s": 30,
    }
    r1 = run_job(job, settings, store=store, rng=rng)
    assert r1.status == "success"
    mon1 = r1.details["monitor"] if r1.details else None
    assert mon1 is not None and mon1["baseline_created"] is True
    assert mon1["changed"] is False

    r2 = run_job(job, settings, store=store, rng=rng)
    assert r2.status == "success"
    mon2 = r2.details["monitor"] if r2.details else None
    assert mon2 is not None and mon2["baseline_created"] is False
    assert mon2["changed"] is False
    assert mon2["sha256"] == mon2["baseline_sha256"]

    r3 = run_job({**job, "url": f"{mocksite_base}/krefeld.html"}, settings, store=store, rng=rng)
    assert r3.status == "success"
    mon3 = r3.details["monitor"] if r3.details else None
    assert mon3 is not None and mon3["changed"] is True
    assert mon3["diff_lines"] > 0
    assert mon3["sha256"] != mon3["baseline_sha256"]


def test_two_parallel_jobs_with_isolated_profiles_succeed(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    # B-22: two jobs in parallel on separate profile subdirs (like two daemon workers)
    # must both succeed — never two browsers on one profile
    import threading

    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    results: dict[str, object] = {}
    errors: list[BaseException] = []

    def _run(name: str, subdir: str) -> None:
        try:
            job = {
                "job_id": f"smoke-par-{name}",
                "type": "screenshot",
                "url": f"{mocksite_base}/news.html",
                "timeout_s": 60,
            }
            results[name] = run_job(job, settings, store=store, rng=rng, profile_subdir=subdir)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [
        threading.Thread(target=_run, args=("a", "chromium-a")),
        threading.Thread(target=_run, args=("b", "chromium-b")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=180)
    assert not errors
    assert results["a"].status == "success"  # type: ignore[attr-defined]
    assert results["b"].status == "success"  # type: ignore[attr-defined]
    assert Path(settings.profile_dir / "chromium-a").is_dir()
    assert Path(settings.profile_dir / "chromium-b").is_dir()


# --- B-59: raw post step (CGI device fallback) ---


class _PostEchoHandler(SimpleHTTPRequestHandler):
    """GET serves the mocksite; POST echoes method/length/body so a post step can verify."""

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8", "replace")
        payload = f"posted:{self.command}:{len(body)}:{body[:64]}".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def test_browse_post_step_smoke(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    handler = partial(_PostEchoHandler, directory=str(MOCKSITE_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        job = _browse_job(
            base,
            job_id="smoke-browse-post",
            success_text="Kontaktformular",  # GET / serves mocksite index.html
            steps=[
                {
                    "action": "post",
                    "url": "/port_set.cgi?g_port_state=0xEF",
                    "method": "POST",
                    "body": "g_port_state=0xEF",
                    "expect_status": 200,
                    "expect_text": "posted:POST:17:g_port_state=0xEF",
                }
            ],
        )
        result = run_job(job, settings, store=store, rng=rng)
        assert result.status == "success", result.error
        assert result.details is not None and "extracts" in result.details
        rec = result.details["extracts"][0]
        assert rec["what"] == "post"
        assert rec["method"] == "POST"
        assert rec["status"] == 200
        assert "g_port_state=0xEF" in rec["preview"]
        # query string stripped from the reported URL (anti-leak, like final_url)
        assert rec["url"] == f"{base}/port_set.cgi"
        assert rec["path"] is not None and Path(rec["path"]).is_file()
    finally:
        server.shutdown()
        server.server_close()


def test_browse_post_step_http_error_smoke(
    settings: Settings,
    store: ProfileStore,
    rng: random.Random,
    mocksite_base: str,
    browser_available: bool,
) -> None:
    if not browser_available:
        pytest.skip("playwright chromium is not installed in this environment")
    # plain http.server answers POST with 501 -> expect_status=200 must fail cleanly
    job = _browse_job(
        mocksite_base,
        job_id="smoke-browse-post-501",
        steps=[
            {"action": "post", "url": "/nope.cgi", "body": "a=1", "expect_status": 200},
        ],
    )
    result = run_job(job, settings, store=store, rng=rng)
    assert result.status == "failed"
    assert result.error is not None
    assert result.error.taxonomy == "page_structure_changed"
    assert "expected HTTP 200, got 501" in result.error.message

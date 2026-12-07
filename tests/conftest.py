from __future__ import annotations

import os
import random
import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pagerunner.config import Settings
from pagerunner.session.profile import ProfileStore

MOCKSITE_DIR = Path(__file__).resolve().parent.parent / "mocksite"

SYNTHETIC_VALUES: dict[str, object] = {
    "first_name": "Erika",
    "last_name": "Musterfrau",
    "zip": "12345",
    "name": "Erika Musterfrau",
    "name_work": "Erika Arbeit",
    "email": "erika@example.invalid",
    "message": "Hallo von der Mock-Seite",
    "country": "Germany",
    "birthdate": "1990-01-01",
}


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args: object) -> None:
        return


def _headless_for_tests() -> bool:
    """B-60: headful when a display exists (CI main under xvfb-run, Pi service) — five
    integration tests wedged in headless chromium on the GH runners; headless otherwise."""
    return not os.environ.get("DISPLAY")


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        profile_dir=tmp_path / "profile",
        artifact_dir=tmp_path / "artifacts",
        state_dir=tmp_path / "state",
        credentials_store=tmp_path / "credentials.enc",
        allow_login_jobs=True,
        headless=_headless_for_tests(),
        job_timeout_s=60,  # B-60: headful chromium under xvfb is slower on shared CI runners
        poll_interval_s=0.1,
        health_port=0,
    )


@pytest.fixture
def store(settings: Settings) -> ProfileStore:
    profile_store = ProfileStore(settings.profile_dir)
    profile_store.save(SYNTHETIC_VALUES)
    return profile_store


@pytest.fixture
def rng() -> random.Random:
    return random.Random(20260117)


@pytest.fixture(scope="session")
def browser_available() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            browser.close()
    except Exception:
        return False
    return True


@pytest.fixture(scope="module")
def mocksite_base() -> Iterator[str]:
    handler = partial(_QuietHandler, directory=str(MOCKSITE_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()

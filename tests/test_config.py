from __future__ import annotations

from pathlib import Path

import pytest

from pagerunner.config import load_settings


def test_defaults() -> None:
    settings = load_settings(env={})
    assert settings.job_endpoint is None
    assert settings.api_key is None
    assert settings.headless is False
    assert settings.health_host == "127.0.0.1"
    assert settings.job_timeout_s == 300
    assert settings.max_concurrency == 1
    assert settings.outbox_dir.name == "outbox"
    assert settings.state_dir.name == "state"


def test_env_overrides() -> None:
    settings = load_settings(
        env={
            "PAGE_RUNNER_JOB_ENDPOINT": "https://jobs.example.invalid/next",
            "PAGE_RUNNER_API_KEY": "secret-value",
            "PAGE_RUNNER_HEADLESS": "true",
            "PAGE_RUNNER_HEALTH_PORT": "9999",
            "PAGE_RUNNER_PROFILE_DIR": "/tmp/pr-profile",
        }
    )
    assert settings.job_endpoint == "https://jobs.example.invalid/next"
    assert settings.api_key == "secret-value"
    assert settings.headless is True
    assert settings.health_port == 9999
    assert str(settings.profile_dir) == "/tmp/pr-profile"


def test_health_host_must_be_loopback() -> None:
    with pytest.raises(ValueError, match="loopback"):
        load_settings(env={"PAGE_RUNNER_HEALTH_HOST": "0.0.0.0"})


def test_unreadable_env_file_raises_clean_error(tmp_path: Path) -> None:
    import os

    if os.geteuid() == 0:  # root can read anything; the scenario is non-root only
        pytest.skip("needs non-root")
    env_file = tmp_path / "env"
    env_file.write_text("PAGE_RUNNER_API_KEY=x\n", encoding="utf-8")
    env_file.chmod(0o000)
    with pytest.raises(ValueError, match="cannot read env file"):
        load_settings(env_file=env_file)


def test_overlay_library_settings_defaults_and_overrides(tmp_path: Path) -> None:
    defaults = load_settings(env={})
    assert defaults.overlay_library_file is None  # -> repo-shipped data/overlay_selectors.txt
    assert defaults.learned_selectors_file is None  # -> <state_dir>/learned_overlay_selectors.txt
    overridden = load_settings(
        env={
            "PAGE_RUNNER_OVERLAY_LIBRARY_FILE": str(tmp_path / "lib.txt"),
            "PAGE_RUNNER_LEARNED_SELECTORS_FILE": str(tmp_path / "learned.txt"),
        }
    )
    assert overridden.overlay_library_file == tmp_path / "lib.txt"
    assert overridden.learned_selectors_file == tmp_path / "learned.txt"


def test_test_headless_default_follows_display(monkeypatch: pytest.MonkeyPatch) -> None:
    # B-60: with a DISPLAY (CI main under xvfb-run, Pi) tests launch headful; otherwise headless
    import conftest

    monkeypatch.delenv("DISPLAY", raising=False)
    assert conftest._headless_for_tests() is True
    monkeypatch.setenv("DISPLAY", ":99")
    assert conftest._headless_for_tests() is False

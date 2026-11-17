from __future__ import annotations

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

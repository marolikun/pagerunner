from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})


def _default_profile_dir() -> Path:
    return Path("~/.local/share/pagerunner/profile").expanduser()


def _default_artifact_dir() -> Path:
    return Path("~/.local/share/pagerunner/artifacts").expanduser()


def _default_outbox_dir() -> Path:
    return Path("~/.local/share/pagerunner/outbox").expanduser()


def _default_state_dir() -> Path:
    return Path("~/.local/share/pagerunner/state").expanduser()


def _default_credentials_store() -> Path:
    return Path("~/.local/share/pagerunner/state/credentials.enc").expanduser()


@dataclass(frozen=True)
class Settings:
    job_endpoint: str | None = None
    result_endpoint: str | None = None
    api_key: str | None = None
    gateway_api_key: str | None = None
    profile_dir: Path = field(default_factory=_default_profile_dir)
    artifact_dir: Path = field(default_factory=_default_artifact_dir)
    outbox_dir: Path = field(default_factory=_default_outbox_dir)
    state_dir: Path = field(default_factory=_default_state_dir)
    credentials_store: Path = field(default_factory=_default_credentials_store)
    # Extra overlay/cookie-banner selector library file; None = use the repo-shipped
    # data/overlay_selectors.txt when present.
    overlay_library_file: Path | None = None
    # Where the runner persists selectors it learns at runtime (self-learning overlay
    # library); None = <state_dir>/learned_overlay_selectors.txt.
    learned_selectors_file: Path | None = None
    # Extra bot-wall/captcha pattern file (B-36); None = use the repo-shipped
    # data/bot_wall_patterns.txt when present. Read-only, never self-learned.
    bot_wall_patterns_file: Path | None = None
    # B-44: evidence retention — artifacts older than this many days are pruned by
    # `pagerunner artifacts prune` (systemd timer pagerunner-artifacts.timer). 0 = off.
    artifact_retention_days: int = 90
    # B-47: encrypted Chromium-profile backups (`pagerunner profilebackup …`).
    # None = <state_dir>/profile-backups. Keep the newest N backups; 0 = keep all.
    profile_backup_dir: Path | None = None
    profile_backup_keep: int = 4
    allow_login_jobs: bool = False
    allowed_hosts: list[str] = field(default_factory=lambda: ["*"])
    headless: bool = False
    job_timeout_s: int = 300
    poll_interval_s: float = 5.0
    health_host: str = "127.0.0.1"
    health_port: int = 8080
    max_concurrency: int = 1
    # B-27 politeness (good-citizen pacing): minimum delay between job starts, globally
    # and per target host. 0.0 = off (previous behaviour). Enforced before a job starts,
    # persisted in <state_dir>/politeness.json so it survives restarts.
    min_job_delay_s: float = 0.0
    per_host_delay_s: float = 0.0

    def resolved_profile_backup_dir(self) -> Path:
        """B-47: profile backup dir; default <state_dir>/profile-backups."""
        if self.profile_backup_dir is not None:
            return self.profile_backup_dir
        return self.state_dir / "profile-backups"


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in {"1", "true", "yes", "on"}


# B-27: politeness delays are seconds, clamped to [0, 24h]
_MAX_DELAY_S = 86_400.0


def _parse_delay(raw: str) -> float:
    value = float(raw)
    if value < 0:
        raise ValueError(f"delay must be >= 0, got {value}")
    return min(value, _MAX_DELAY_S)


def load_settings(
    env: Mapping[str, str] | None = None,
    env_file: str | Path | None = None,
) -> Settings:
    """Load settings from a mapping, or from the process environment / a dotenv file."""
    source: Mapping[str, str]
    if env is not None:
        source = env
    else:
        if env_file is not None:
            try:
                load_dotenv(env_file, override=False)
            except OSError as exc:
                raise ValueError(
                    f"cannot read env file {env_file}: {exc} — pass the variables inline via "
                    "the process environment instead (e.g. env PAGE_RUNNER_PROFILE_DIR=... "
                    "python -m pagerunner profile set <ref>)"
                ) from exc
        else:
            load_dotenv(override=False)
        source = os.environ

    def get(name: str, default: str) -> str:
        value = source.get(name)
        if value is None or value == "":
            return default
        return value

    health_host = get("PAGE_RUNNER_HEALTH_HOST", "127.0.0.1")
    if health_host not in _LOOPBACK_HOSTS:
        raise ValueError(
            "PAGE_RUNNER_HEALTH_HOST must be a loopback address "
            f"(one of {sorted(_LOOPBACK_HOSTS)}), got {health_host!r}"
        )
    return Settings(
        job_endpoint=get("PAGE_RUNNER_JOB_ENDPOINT", "") or None,
        result_endpoint=get("PAGE_RUNNER_RESULT_ENDPOINT", "") or None,
        api_key=get("PAGE_RUNNER_API_KEY", "") or None,
        gateway_api_key=get("PAGE_RUNNER_GATEWAY_API_KEY", "") or None,
        profile_dir=Path(get("PAGE_RUNNER_PROFILE_DIR", str(_default_profile_dir()))).expanduser(),
        artifact_dir=Path(
            get("PAGE_RUNNER_ARTIFACT_DIR", str(_default_artifact_dir()))
        ).expanduser(),
        outbox_dir=Path(get("PAGE_RUNNER_OUTBOX_DIR", str(_default_outbox_dir()))).expanduser(),
        state_dir=Path(get("PAGE_RUNNER_STATE_DIR", str(_default_state_dir()))).expanduser(),
        credentials_store=Path(
            get("PAGE_RUNNER_CREDENTIALS_STORE", str(_default_credentials_store()))
        ).expanduser(),
        overlay_library_file=(
            Path(get("PAGE_RUNNER_OVERLAY_LIBRARY_FILE", "")).expanduser()
            if get("PAGE_RUNNER_OVERLAY_LIBRARY_FILE", "")
            else None
        ),
        learned_selectors_file=(
            Path(get("PAGE_RUNNER_LEARNED_SELECTORS_FILE", "")).expanduser()
            if get("PAGE_RUNNER_LEARNED_SELECTORS_FILE", "")
            else None
        ),
        bot_wall_patterns_file=(
            Path(get("PAGE_RUNNER_BOT_WALL_PATTERNS_FILE", "")).expanduser()
            if get("PAGE_RUNNER_BOT_WALL_PATTERNS_FILE", "")
            else None
        ),
        artifact_retention_days=int(get("PAGE_RUNNER_ARTIFACT_RETENTION_DAYS", "90")),
        profile_backup_dir=(
            Path(get("PAGE_RUNNER_PROFILE_BACKUP_DIR", "")).expanduser()
            if get("PAGE_RUNNER_PROFILE_BACKUP_DIR", "")
            else None
        ),
        profile_backup_keep=int(get("PAGE_RUNNER_PROFILE_BACKUP_KEEP", "4")),
        allow_login_jobs=_parse_bool(get("PAGE_RUNNER_ALLOW_LOGIN_JOBS", "false")),
        allowed_hosts=[
            entry.strip().lower()
            for entry in get("PAGE_RUNNER_ALLOWED_HOSTS", "*").split(",")
            if entry.strip()
        ],
        headless=_parse_bool(get("PAGE_RUNNER_HEADLESS", "false")),
        job_timeout_s=int(get("PAGE_RUNNER_JOB_TIMEOUT_S", "300")),
        poll_interval_s=float(get("PAGE_RUNNER_POLL_INTERVAL_S", "5")),
        health_host=health_host,
        health_port=int(get("PAGE_RUNNER_HEALTH_PORT", "8080")),
        max_concurrency=int(get("PAGE_RUNNER_MAX_CONCURRENCY", "1")),
        min_job_delay_s=_parse_delay(get("PAGE_RUNNER_MIN_JOB_DELAY_S", "0")),
        per_host_delay_s=_parse_delay(get("PAGE_RUNNER_PER_HOST_DELAY_S", "0")),
    )

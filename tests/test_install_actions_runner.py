from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "install-actions-runner.sh"


def _run(args: list[str], env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "ACTIONS_RUNNER_TOKEN"}
    if env_extra:
        env.update(env_extra)
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env=env)


def test_dry_run_plans_without_token_or_network() -> None:
    result = _run(["--dry-run"])
    assert result.returncode == 0
    out = result.stdout
    assert "actions-runner-linux-arm64-2.338.2.tar.gz" in out
    assert "config.sh" in out and "--unattended" in out
    assert "actions-runner.service" in out and "enable --now" in out
    assert "pi-runner" in out and "'pi'" in out
    # plan must not contain any token (none was given)
    assert "token" not in out.lower() or "not shown" in out


def test_missing_token_fails_with_usage() -> None:
    # not root in the test env -> either root-check or token-check fires; both exit 2
    result = _run([])
    assert result.returncode == 2
    assert "token" in (result.stderr + result.stdout).lower()


def test_token_is_never_printed_even_in_dry_run_plan() -> None:
    result = _run(["--dry-run"], env_extra={"ACTIONS_RUNNER_TOKEN": "super-secret-token-123"})
    assert result.returncode == 0
    assert "super-secret-token-123" not in result.stdout
    assert "super-secret-token-123" not in result.stderr


def test_version_and_labels_overridable_in_plan() -> None:
    result = _run(
        ["--dry-run"],
        env_extra={"RUNNER_VERSION": "2.338.1", "RUNNER_NAME": "pi2", "RUNNER_LABELS": "pi,gpu"},
    )
    assert result.returncode == 0
    assert "actions-runner-linux-arm64-2.338.1.tar.gz" in result.stdout
    assert "pi2" in result.stdout and "pi,gpu" in result.stdout

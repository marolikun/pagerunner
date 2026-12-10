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
    # CI venv with dev deps (pytest) must be part of the plan (B-64 live fix)
    assert "/opt/pagerunner-ci-venv" in out and "requirements-dev.txt" in out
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
        env_extra={
            "PI_RUNNER_VERSION": "2.338.1",
            "PI_RUNNER_NAME": "pi2",
            "PI_RUNNER_LABELS": "pi,gpu",
        },
    )
    assert result.returncode == 0
    assert "actions-runner-linux-arm64-2.338.1.tar.gz" in result.stdout
    assert "pi2" in result.stdout and "pi,gpu" in result.stdout


def test_interactive_prompt_when_tty_and_no_token() -> None:
    # no token in env/args + stdin is a tty -> the script must ASK (read -s) instead of
    # failing; in the sandbox we are not root, so after the prompt it exits 2 (root check)
    import os
    import pty
    import select
    import time

    pid, fd = pty.fork()
    if pid == 0:
        env = {k: v for k, v in os.environ.items() if k != "ACTIONS_RUNNER_TOKEN"}
        os.execvpe("bash", ["bash", str(SCRIPT)], env)
    buf = b""
    deadline = time.time() + 5
    while time.time() < deadline and b"token" not in buf.lower():
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                buf += os.read(fd, 4096)
            except OSError:
                break
    os.write(fd, b"dummy-token\n")
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    assert b"token" in buf.lower()  # prompt was shown
    # sandbox is not root -> after the prompt the root check fires (exit 2)
    assert os.waitstatus_to_exitcode(status) == 2
    # the typed token must not be echoed back by read -s
    assert b"dummy-token" not in buf


def test_prompt_accepts_whole_config_line_and_extracts_value_safely() -> None:
    # pasting the dialog's './config.sh --url ... --token SECRET --unattended' line must
    # extract SECRET — and read -s must not echo any of it
    import os
    import pty
    import select
    import time

    pid, fd = pty.fork()
    if pid == 0:
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("ACTIONS_RUNNER_TOKEN", "ACTIONS_RUNNER_JITCONFIG")
        }
        os.execvpe("bash", ["bash", str(SCRIPT)], env)  # noqa: S606
    buf = b""
    deadline = time.time() + 5
    while time.time() < deadline and b"hidden" not in buf:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                buf += os.read(fd, 4096)
            except OSError:
                break
    os.write(fd, b"./config.sh --url https://github.com/x/y --token SECRET123 --unattended\n")
    _, status = os.waitpid(pid, 0)
    os.close(fd)
    assert os.waitstatus_to_exitcode(status) == 2  # root check in sandbox
    assert b"SECRET123" not in buf  # never echoed


def test_pasted_token_is_sanitized() -> None:
    # regression: a pasted config line with trailing line-continuation backslash must not
    # end up in the token (would 404 at runner-registration)
    src = SCRIPT.read_text(encoding="utf-8")
    assert "_sanitize" in src
    assert "tr -d" in src
    # and the extraction+sanitize pipeline itself:
    import subprocess as sp

    line = "./config.sh --url https://github.com/x/y --token ABC123XYZ \\"
    out = sp.run(
        [
            "bash",
            "-c",
            '_sanitize() { printf "%s" "$1" | tr -d \'"\\134\\r\'; }; '
            'v="$(printf "%s" "$1" | sed -n "s/.*--token[[:space:]]\\([^[:space:]]*\\).*/\\1/p")"; '
            'printf "%s" "$v" | { read -r x; printf "%s" "$(_sanitize "$x")"; }',
            "bash",
            line,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out == "ABC123XYZ"


def test_service_unit_readwritepaths_only_existing_dirs() -> None:
    # regression (B-64 live): ReadWritePaths must NOT list optional dirs like
    # $HOME/.cache — if missing, systemd fails with 226/NAMESPACE before spawning
    unit = (Path(__file__).resolve().parents[1] / "deploy" / "actions-runner.service").read_text(
        encoding="utf-8"
    )
    rw = next(line for line in unit.splitlines() if line.startswith("ReadWritePaths="))
    # runner dir + $HOME (CI jobs need writable HOME; both dirs must exist — a missing
    # dir in ReadWritePaths crashes the unit with 226/NAMESPACE, live RCA #156)
    assert rw == "ReadWritePaths=/opt/actions-runner /home/pagerunner"
    assert "ProtectSystem=strict" in unit
    assert "User=pagerunner" in unit
    assert "ExecStart=/opt/actions-runner/run.sh" in unit


def test_jitconfig_env_is_never_printed() -> None:
    result = _run(["--dry-run"], env_extra={"ACTIONS_RUNNER_JITCONFIG": "jit-secret-456"})
    assert result.returncode == 0
    assert "jit-secret-456" not in result.stdout
    assert "jit-secret-456" not in result.stderr


def test_rerun_removes_existing_registration() -> None:
    # re-run safe: if .credentials exists, the old registration is removed before
    # config.sh runs (config.sh would otherwise refuse with "already configured")
    src = SCRIPT.read_text(encoding="utf-8")
    assert ".credentials" in src
    assert 'config.sh" remove --token' in src


def test_reserved_runner_env_vars_do_not_leak_into_plan() -> None:
    # regression: on GitHub-hosted runners RUNNER_NAME etc. are reserved env vars —
    # the script must use the PI_RUNNER_* namespace and ignore them (B-64 CI fix)
    result = _run(
        ["--dry-run"],
        env_extra={
            "RUNNER_NAME": "GitHub Actions 999",
            "RUNNER_VERSION": "9.9.9",
            "RUNNER_DIR": "/evil",
        },
    )
    assert result.returncode == 0
    assert "pi-runner" in result.stdout
    assert "GitHub Actions 999" not in result.stdout
    assert "9.9.9" not in result.stdout
    assert "/evil" not in result.stdout
    assert "/opt/actions-runner" in result.stdout

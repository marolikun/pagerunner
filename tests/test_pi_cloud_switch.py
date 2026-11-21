"""Guards for tools/pi-cloud-switch.sh (the one-shot Pi cloud switch, B-28)."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools" / "pi-cloud-switch.sh"


def test_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file()
    assert SCRIPT.stat().st_mode & 0o111, "pi-cloud-switch.sh must be executable"


def test_script_bash_syntax_ok() -> None:
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_script_help_runs_without_root() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "sudo bash" in result.stdout
    assert "--dry-run" in result.stdout


def test_script_rejects_unknown_argument() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 2
    assert "unknown argument" in result.stderr


def test_script_never_prints_key_material_in_dry_run(tmp_path: Path) -> None:
    """Dry run with a planted CLI config must resolve the key but only print its length."""
    import json

    fake_home = tmp_path / "home"
    (fake_home / ".mistral").mkdir(parents=True)
    secret = "sk-test-secret-value-0123456789"
    (fake_home / ".mistral" / "config.json").write_text(
        json.dumps({"api_key": secret}), encoding="utf-8"
    )
    env = {
        "HOME": str(fake_home),
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "MISTRAL_CONFIG_DIR": str(fake_home / ".mistral"),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", "--repo-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert secret not in result.stdout + result.stderr
    assert f"length {len(secret)}" in result.stdout

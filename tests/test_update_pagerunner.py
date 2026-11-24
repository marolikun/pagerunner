"""Guards for tools/update-pagerunner.sh (pull-based service update, runbook §6)."""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools" / "update-pagerunner.sh"


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(
        ["git", "-c", "user.email=test@example.invalid", "-c", "user.name=Test", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _make_origin_with_clone(tmp_path: Path) -> tuple[Path, Path]:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(origin)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True)
    (work / "requirements.txt").write_text("playwright==1.65.2\n", encoding="utf-8")
    _git("add", "-A", cwd=work)
    _git("commit", "-q", "-m", "init", cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    return work, clone


def test_script_exists_and_is_executable() -> None:
    assert SCRIPT.is_file()
    assert SCRIPT.stat().st_mode & 0o111, "update-pagerunner.sh must be executable"


def test_script_bash_syntax_ok() -> None:
    result = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_script_help_runs_without_root() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--help"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 0, result.stderr
    assert "--dry-run" in result.stdout
    assert "--repo-dir" in result.stdout


def test_script_rejects_unknown_argument() -> None:
    result = subprocess.run(
        ["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True, timeout=30
    )
    assert result.returncode == 2
    assert "unknown argument" in result.stderr


def test_dry_run_reports_up_to_date(tmp_path: Path) -> None:
    _, clone = _make_origin_with_clone(tmp_path)
    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", "--repo-dir", str(clone)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "already up to date" in result.stdout


def test_dry_run_plans_dependency_and_browser_steps(tmp_path: Path) -> None:
    work, clone = _make_origin_with_clone(tmp_path)
    (work / "requirements.txt").write_text(
        "playwright==1.66.0\npydantic==2.14.4\n", encoding="utf-8"
    )
    _git("add", "-A", cwd=work)
    _git("commit", "-q", "-m", "bump playwright", cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)

    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", "--yes", "--repo-dir", str(clone)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert "update available" in result.stdout
    assert "DRY RUN" in result.stdout
    assert "pip install -r requirements.txt" in result.stdout
    assert "playwright install chromium" in result.stdout
    assert "systemctl restart pagerunner" in result.stdout
    assert "reset --hard" in result.stdout  # rollback hint


def test_dry_run_changes_nothing(tmp_path: Path) -> None:
    work, clone = _make_origin_with_clone(tmp_path)
    (work / "requirements.txt").write_text("playwright==1.66.0\n", encoding="utf-8")
    _git("add", "-A", cwd=work)
    _git("commit", "-q", "-m", "bump", cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)

    before = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True, check=True
    ).stdout.strip()
    result = subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", "--yes", "--repo-dir", str(clone)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    after = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=clone, capture_output=True, text=True, check=True
    ).stdout.strip()
    assert before == after, "dry-run must not move HEAD"

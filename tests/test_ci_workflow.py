from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]  # types-PyYAML not in dev deps

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _load() -> Any:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_triggers_push_main_and_pr_main() -> None:
    on = _load()[True] if True in _load() else _load()["on"]  # yaml parses `on` as bool
    assert on["push"]["branches"] == ["main"]
    assert on["pull_request"]["branches"] == ["main"]


def test_unit_job_is_required_gate_on_gh_hosted() -> None:
    unit = _load()["jobs"]["unit"]
    assert unit["runs-on"] == "ubuntu-latest"
    steps = [s.get("name") or s.get("uses") for s in unit["steps"]]
    assert any("gitleaks" in str(s) for s in steps)
    run = unit["steps"][-1].get("run", "")
    assert "pytest" in run and "not integration" in run and "--cov" in run


def test_integration_runs_on_selfhosted_pi_label_b64() -> None:
    integration = _load()["jobs"]["integration"]
    # B-64: self-hosted Pi runner, not the flaky GH-hosted runners
    assert integration["runs-on"] == ["self-hosted", "pi"]
    # safety: only main pushes (never fork PRs on a self-hosted runner), never blocking
    assert integration["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert integration["needs"] == "unit"
    assert integration["continue-on-error"] is True
    # Pi env for prebuilt browsers/node
    env = integration["env"]
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == "/opt/pagerunner-browsers"
    assert env["PLAYWRIGHT_NODEJS_PATH"] == "/usr/bin/node"
    # pytest step uses the service venv with PYTHONPATH at the checkout on pi-runner
    run = integration["steps"][-1]["run"]
    assert "pi-runner" in run
    assert "PYTHONPATH" in run and "GITHUB_WORKSPACE/src" in run
    # dedicated CI venv with dev deps (service venv has runtime deps only — no pytest)
    assert "/opt/pagerunner-ci-venv/bin/python" in run
    assert "-m integration" in run


def test_integration_setup_steps_skip_on_pi_runner() -> None:
    integration = _load()["jobs"]["integration"]
    conditional = [s for s in integration["steps"] if s.get("if")]
    # setup-python, pip install, playwright/xvfb installs are GH-hosted fallback only
    assert len(conditional) >= 5
    assert all(s["if"] == "runner.name != 'pi-runner'" for s in conditional)


def test_pytest_timeout_uses_thread_method_not_signal() -> None:
    # B-64 live RCA: pytest-timeout's default signal method (SIGALRM) wedges Playwright's
    # sync API driver — browse smoke tests hung until the watchdog fired (GH + pi-runner)
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    ini = cfg["tool"]["pytest"]["ini_options"]
    assert ini["timeout_method"] == "thread"
    assert "--timeout=" in ini["addopts"]

from __future__ import annotations

import getpass
from pathlib import Path

import pytest

from pagerunner.__main__ import build_parser, main
from pagerunner.session.credentials import CredentialStore


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])
    assert args.job_file is None
    assert args.env_file is None


def test_parser_accepts_job_file(tmp_path: Path) -> None:
    job_file = tmp_path / "job.json"
    job_file.write_text("{}", encoding="utf-8")
    args = build_parser().parse_args(["--job-file", str(job_file)])
    assert args.job_file == job_file


def test_version_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "pagerunner" in capsys.readouterr().out


def test_credentials_list_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(tmp_path / "c.enc"))
    assert main(["credentials", "list"]) == 0
    assert capsys.readouterr().out == ""


def test_credentials_set_uses_getpass_and_never_prints_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = tmp_path / "c.enc"
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(store_path))
    monkeypatch.setattr("builtins.input", lambda prompt="": "admin")
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "pw-123")
    assert main(["credentials", "set", "router"]) == 0
    assert "pw-123" not in capsys.readouterr().out
    assert CredentialStore(store_path).get("router").password == "pw-123"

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


def test_result_log_extra_includes_outcome_fields() -> None:
    from datetime import UTC, datetime

    from pagerunner.__main__ import _result_log_extra
    from pagerunner.models.result import ErrorPayload, Result

    ok = Result(
        job_id="j-ok",
        status="success",
        final_url="https://rp-online.de/",
        screenshot="/var/lib/pagerunner/artifacts/j-ok.jpg",
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    extra = _result_log_extra(ok)
    assert extra == {
        "job_id": "j-ok",
        "status": "success",
        "final_url": "https://rp-online.de/",
        "screenshot": "/var/lib/pagerunner/artifacts/j-ok.jpg",
    }
    failed = Result(
        job_id="j-bad",
        status="failed",
        error=ErrorPayload(taxonomy="timeout", message="nav timed out", job_id="j-bad", details={}),
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    extra = _result_log_extra(failed)
    assert extra["status"] == "failed"
    assert extra["error"] == "nav timed out"
    assert extra["final_url"] is None


def test_profile_list_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(tmp_path / "profile"))
    assert main(["profile", "list"]) == 0
    assert capsys.readouterr().out == ""


def test_profile_set_uses_getpass_and_never_prints_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    profile_dir = tmp_path / "profile"
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile_dir))
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "super-secret-value")
    assert main(["profile", "set", "phone"]) == 0
    out = capsys.readouterr().out
    assert "phone" in out
    assert "super-secret-value" not in out  # value never printed
    # stored privately and readable by ref name only
    from pagerunner.session.profile import ProfileStore

    store = ProfileStore(profile_dir)
    assert store.get("phone") == "super-secret-value"
    assert store.list_refs() == ["phone"]
    assert main(["profile", "delete", "phone"]) == 0
    assert store.list_refs() == []


# --- B-46: --allow-host on set + hosts listing (names only, never values) ---


def test_credentials_set_allow_host_and_hosts_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = tmp_path / "c.enc"
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(store_path))
    monkeypatch.setattr("builtins.input", lambda prompt="": "admin")
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "pw-123")
    assert (
        main(
            [
                "credentials",
                "set",
                "router",
                "--allow-host",
                "192.168.0.1",
                "--allow-host",
                "fritz.box",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "pw-123" not in out
    assert "192.168.0.1" in out
    assert CredentialStore(store_path).allowed_hosts("router") == ["192.168.0.1", "fritz.box"]
    assert main(["credentials", "hosts"]) == 0
    out = capsys.readouterr().out
    assert "router" in out and "192.168.0.1" in out and "fritz.box" in out and "pw-123" not in out


def test_profile_set_allow_host_and_hosts_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pagerunner.session.profile import ProfileStore

    profile_dir = tmp_path / "profile"
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile_dir))
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "geheim-456")
    assert main(["profile", "set", "email_work", "--allow-host", "work.example"]) == 0
    out = capsys.readouterr().out
    assert "geheim-456" not in out and "work.example" in out
    assert ProfileStore(profile_dir).allowed_hosts("email_work") == ["work.example"]
    assert main(["profile", "hosts"]) == 0
    out = capsys.readouterr().out
    assert "email_work" in out and "work.example" in out and "geheim-456" not in out


# --- B-49: sitecredential CLI (names only, never values) ---


def test_sitecredential_set_list_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    profile_dir = tmp_path / "profile"
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile_dir))
    assert main(["sitecredential", "list"]) == 0
    assert "(no site credential mappings" in capsys.readouterr().out
    assert main(["sitecredential", "set", "192.168.0.17", "switch_17"]) == 0
    assert main(["sitecredential", "set", "default", "fallback"]) == 0
    assert main(["sitecredential", "list"]) == 0
    out = capsys.readouterr().out
    assert "192.168.0.17 -> switch_17" in out and "default -> fallback" in out
    assert main(["sitecredential", "delete", "default"]) == 0
    capsys.readouterr()  # clear delete output
    assert main(["sitecredential", "list"]) == 0
    assert "default" not in capsys.readouterr().out


def test_credentials_set_rejects_dotted_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store_path = tmp_path / "c.enc"
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(store_path))
    monkeypatch.setattr("builtins.input", lambda prompt="": "admin")
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "pw-123")
    # B-55: same pattern as the job schema — a dotted ref is storable nowhere usable
    assert main(["credentials", "set", "192.168.0.17"]) == 2
    assert "invalid ref" in capsys.readouterr().err
    assert CredentialStore(store_path).list_refs() == []


def test_profile_set_rejects_dotted_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(tmp_path / "profile"))
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "secret")
    assert main(["profile", "set", "192.168.0.17"]) == 2
    assert "invalid ref" in capsys.readouterr().err


def test_sitecredential_set_rejects_dotted_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(tmp_path / "profile"))
    assert main(["sitecredential", "set", "192.168.0.17", "192.168.0.17"]) == 2
    assert "invalid ref" in capsys.readouterr().err
    assert main(["sitecredential", "set", "192.168.0.17", "switch_17"]) == 0

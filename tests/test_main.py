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


# --- B-61: siteprofile init — one-shot host setup (values prompted, never printed) ---


def test_siteprofile_init_creates_scoped_refs_and_mapping_never_prints_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    from pagerunner.session.profile import ProfileStore

    profile_dir = tmp_path / "profile"
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile_dir))
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(tmp_path / "c.enc"))
    answers = iter(["Erika", "", "erika@example.invalid", "12345"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    rc = main(["siteprofile", "init", "campact.de", "--fields", "first_name,last_name,email,zip"])
    assert rc == 0
    out = capsys.readouterr().out
    for secret in ("Erika", "erika@example.invalid", "12345"):
        assert secret not in out  # values never printed
    assert '"profile": "campact"' in out
    store = ProfileStore(profile_dir)
    assert store.get("first_name") == "Erika"
    assert store.allowed_hosts("first_name") == ["campact.de"]
    assert store.allowed_hosts("email") == ["campact.de"]
    assert store.list_refs() == ["email", "first_name", "zip"]  # last_name skipped (empty)
    profiles = json.loads((profile_dir / "site_profiles.json").read_text(encoding="utf-8"))
    assert profiles == {
        "campact": {"campact.de": {"first_name": "first_name", "email": "email", "zip": "zip"}}
    }


def test_siteprofile_init_login_and_existing_global_ref_not_narrowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import json

    profile_dir = tmp_path / "profile"
    profile_dir.mkdir()
    (profile_dir / "values.json").write_text(
        json.dumps(
            {
                "email": {"value": "global@x", "allowed_hosts": ["*"]},
                "zip": {"value": "11111", "allowed_hosts": ["other.example"]},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile_dir))
    store_path = tmp_path / "c.enc"
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(store_path))
    pw_answers = iter(["new@mail", "99999", "secret-pw"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(pw_answers))
    monkeypatch.setattr("builtins.input", lambda prompt="": "login-user")
    rc = main(
        [
            "siteprofile",
            "init",
            "campact.de",
            "--fields",
            "email,zip",
            "--login",
            "--profile",
            "privat",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    for secret in ("new@mail", "99999", "secret-pw", "login-user"):
        assert secret not in out
    values = json.loads((profile_dir / "values.json").read_text(encoding="utf-8"))
    assert values["email"]["allowed_hosts"] == ["*"]  # global stays global — never narrowed
    assert values["zip"]["allowed_hosts"] == ["other.example", "campact.de"]
    profiles = json.loads((profile_dir / "site_profiles.json").read_text(encoding="utf-8"))
    assert profiles["privat"]["campact.de"] == {"email": "email", "zip": "zip"}
    sc = json.loads((profile_dir / "site_credentials.json").read_text(encoding="utf-8"))
    assert sc == {"campact.de": "campact_de"}
    creds = CredentialStore(store_path)
    assert creds.allowed_hosts("campact_de") == ["campact.de"]
    assert creds.get("campact_de").username == "login-user"


def test_siteprofile_init_rejects_bad_host_and_unknown_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(tmp_path / "profile"))
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(tmp_path / "c.enc"))
    assert main(["siteprofile", "init", "bad..host"]) == 2
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "x")
    assert main(["siteprofile", "init", "campact.de", "--fields", "nope"]) == 2


def test_artifacts_prune_cli_uses_retention_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import os
    import time

    art = tmp_path / "artifacts"
    art.mkdir()
    old = art / "job-old.png"
    old.write_bytes(b"x")
    past = time.time() - 100 * 86_400
    os.utime(old, (past, past))
    new = art / "job-new.png"
    new.write_bytes(b"x")
    monkeypatch.setenv("PAGE_RUNNER_ARTIFACT_DIR", str(art))
    monkeypatch.setenv("PAGE_RUNNER_ARTIFACT_RETENTION_DAYS", "90")
    assert main(["artifacts", "prune"]) == 0
    out = capsys.readouterr().out
    assert "pruned 1 artifact(s)" in out
    assert "job-old.png" in out
    assert not old.exists() and new.exists()


def test_artifacts_prune_cli_days_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import os
    import time

    art = tmp_path / "artifacts"
    art.mkdir()
    mid = art / "job-mid.png"
    mid.write_bytes(b"x")
    past = time.time() - 10 * 86_400
    os.utime(mid, (past, past))
    monkeypatch.setenv("PAGE_RUNNER_ARTIFACT_DIR", str(art))
    monkeypatch.setenv("PAGE_RUNNER_ARTIFACT_RETENTION_DAYS", "90")
    # override: 5 days -> the 10-day-old file is pruned despite the 90-day setting
    assert main(["artifacts", "prune", "--days", "5"]) == 0
    assert "pruned 1 artifact(s)" in capsys.readouterr().out
    assert not mid.exists()
    # --days 0 disables pruning
    mid.write_bytes(b"x")
    assert main(["artifacts", "prune", "--days", "0"]) == 0
    assert "pruned 0 artifact(s)" in capsys.readouterr().out
    assert mid.exists()


def test_profilebackup_cli_create_list_prune(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import pagerunner.backup as backup_mod

    # hermetic: pretend no browser is running
    monkeypatch.setattr(backup_mod, "_chromium_running", lambda proc_root="/proc": False)
    profile = tmp_path / "profile"
    (profile / "chromium" / "Default").mkdir(parents=True)
    (profile / "chromium" / "Default" / "Cookies").write_bytes(b"x")
    (profile / "values.json").write_text('{"name":"secret"}', encoding="utf-8")
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_DIR", str(profile))
    monkeypatch.setenv("PAGE_RUNNER_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("PAGE_RUNNER_CREDENTIALS_STORE", str(tmp_path / "state" / "credentials.enc"))
    monkeypatch.setenv("PAGE_RUNNER_PROFILE_BACKUP_KEEP", "4")

    assert main(["profilebackup", "create"]) == 0
    out = capsys.readouterr().out
    assert "created" in out and "profile-" in out
    backups = tmp_path / "state" / "profile-backups"
    files = list(backups.iterdir())
    assert len(files) == 1 and files[0].name.endswith(".tar.gz.enc")

    assert main(["profilebackup", "list"]) == 0
    assert "profile-" in capsys.readouterr().out

    # vault key was created next to the credentials store, 0600
    import os

    key_file = tmp_path / "state" / "credentials.key"
    assert key_file.exists()
    assert (os.stat(key_file).st_mode & 0o777) == 0o600

    assert main(["profilebackup", "prune", "--keep", "0"]) == 0
    assert "pruned 0 backup(s)" in capsys.readouterr().out

    # restore into a scratch dir (NOT the live profile) roundtrips
    target = tmp_path / "restored"
    assert main(["profilebackup", "restore", str(files[0]), "--into", str(target)]) == 0
    assert (target / "chromium" / "Default" / "Cookies").read_bytes() == b"x"
    assert not (target / "values.json").exists()


def test_daemon_concurrency_uses_per_worker_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # B-22: max_concurrency=3 -> 3 workers, each with its own profile subdir
    # (chromium, chromium-w1, chromium-w2); all jobs processed exactly once
    import json
    import os
    import signal
    import threading
    from datetime import UTC, datetime

    import pagerunner.__main__ as main_mod
    from pagerunner.config import load_settings
    from pagerunner.models.result import Result

    jobs = [
        {"job_id": f"cj-{i}", "type": "screenshot", "url": "https://example.com"} for i in range(6)
    ]

    class FakePoller:
        def __init__(self) -> None:
            self._jobs = list(jobs)
            self._lock = threading.Lock()

        def poll(self) -> dict | None:
            with self._lock:
                return self._jobs.pop(0) if self._jobs else None

    subdirs: list[str] = []
    lock = threading.Lock()

    def fake_run_job(
        raw: dict, settings: object, *, profile_subdir: str = "chromium", **kw: object
    ) -> Result:
        with lock:
            subdirs.append(profile_subdir)
            done = len(subdirs)
        if done == len(jobs):
            # all jobs claimed — stop the daemon cleanly via SIGTERM (main thread handler)
            threading.Timer(0.2, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
        return Result(
            job_id=raw["job_id"],
            status="success",
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )

    monkeypatch.setattr(main_mod, "JobPoller", lambda settings: FakePoller())
    monkeypatch.setattr(main_mod, "run_job", fake_run_job)
    monkeypatch.setattr(main_mod, "deliver", lambda result, settings, outbox: "sent")

    settings = load_settings(
        env={
            "PAGE_RUNNER_PROFILE_DIR": str(tmp_path / "profile"),
            "PAGE_RUNNER_STATE_DIR": str(tmp_path / "state"),
            "PAGE_RUNNER_ARTIFACT_DIR": str(tmp_path / "artifacts"),
            "PAGE_RUNNER_OUTBOX_DIR": str(tmp_path / "outbox"),
            "PAGE_RUNNER_CREDENTIALS_STORE": str(tmp_path / "state" / "credentials.enc"),
            "PAGE_RUNNER_MAX_CONCURRENCY": "3",
            "PAGE_RUNNER_POLL_INTERVAL_S": "0.01",
            "PAGE_RUNNER_HEALTH_PORT": "0",
        }
    )
    assert main_mod._run_daemon(settings) == 0
    assert len(subdirs) == 6
    assert sorted(set(subdirs)) == ["chromium", "chromium-w1", "chromium-w2"]
    entries = json.loads((tmp_path / "state" / "processed.json").read_text(encoding="utf-8"))
    assert len(entries) == 6

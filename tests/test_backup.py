from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

import pagerunner.backup as backup_mod
from pagerunner.backup import (
    create_profile_backup,
    list_backups,
    prune_backups,
    restore_profile_backup,
)
from pagerunner.errors import RunnerError


def _profile(tmp_path: Path) -> Path:
    chrom = tmp_path / "profile" / "chromium" / "Default"
    chrom.mkdir(parents=True)
    (chrom / "Cookies").write_bytes(b"cookie-db")
    (chrom / "Preferences").write_text('{"a":1}', encoding="utf-8")
    # plaintext profile values must NEVER land in a backup
    (tmp_path / "profile" / "values.json").write_text('{"name":"secret"}', encoding="utf-8")
    return tmp_path / "profile"


def _fake_proc(tmp_path: Path, *, chrome: bool = False) -> str:
    proc = tmp_path / "proc"
    (proc / "1").mkdir(parents=True, exist_ok=True)
    cmd = b"/opt/chromium/chrome --headless" if chrome else b"python\x00-m\x00pagerunner"
    (proc / "1" / "cmdline").write_bytes(cmd)
    return str(proc)


_NOW = datetime(2026, 12, 8, 20, 0, 0, tzinfo=UTC)


def test_backup_restore_roundtrip_and_perms(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    out = create_profile_backup(profile, backups, key, proc_root=_fake_proc(tmp_path), now=_NOW)
    assert out.name == "profile-20261208T200000Z.tar.gz.enc"
    assert (os.stat(out).st_mode & 0o777) == 0o600
    assert (os.stat(backups).st_mode & 0o777) == 0o700
    # no plaintext leftovers in the backup dir
    assert [p.name for p in backups.iterdir()] == [out.name]

    target = tmp_path / "restore"
    restored = restore_profile_backup(out, target, key, proc_root=_fake_proc(tmp_path))
    assert restored == target / "chromium"
    assert (restored / "Default" / "Cookies").read_bytes() == b"cookie-db"
    assert (restored / "Default" / "Preferences").read_text(encoding="utf-8") == '{"a":1}'
    # values.json must NOT be part of the backup
    assert not (target / "values.json").exists()


def test_list_backups_newest_first(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    proc = _fake_proc(tmp_path)
    create_profile_backup(
        profile, backups, key, proc_root=proc, now=datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
    )
    create_profile_backup(
        profile, backups, key, proc_root=proc, now=datetime(2026, 12, 8, 0, 0, 0, tzinfo=UTC)
    )
    names = [p.name for p in list_backups(backups)]
    assert names == [
        "profile-20261208T000000Z.tar.gz.enc",
        "profile-20261201T000000Z.tar.gz.enc",
    ]


def test_prune_keeps_newest_and_zero_disables(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    proc = _fake_proc(tmp_path)
    for day in (1, 2, 3):
        create_profile_backup(
            profile, backups, key, proc_root=proc, now=datetime(2026, 12, day, 0, 0, 0, tzinfo=UTC)
        )
    deleted = prune_backups(backups, 2)
    assert deleted == ["profile-20261201T000000Z.tar.gz.enc"]
    assert len(list_backups(backups)) == 2
    assert prune_backups(backups, 0) == []  # disabled
    assert len(list_backups(backups)) == 2


def test_restore_wrong_key_fails_cleanly(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    backups = tmp_path / "backups"
    out = create_profile_backup(
        profile, backups, Fernet.generate_key(), proc_root=_fake_proc(tmp_path), now=_NOW
    )
    with pytest.raises(RunnerError, match="cannot decrypt"):
        restore_profile_backup(
            out, tmp_path / "r", Fernet.generate_key(), proc_root=_fake_proc(tmp_path)
        )


def test_create_and_restore_refuse_when_browser_running(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    with pytest.raises(RunnerError, match="never two browsers"):
        create_profile_backup(profile, backups, key, proc_root=_fake_proc(tmp_path, chrome=True))
    out = create_profile_backup(profile, backups, key, proc_root=_fake_proc(tmp_path), now=_NOW)
    with pytest.raises(RunnerError, match="never two browsers"):
        restore_profile_backup(
            out, tmp_path / "r", key, proc_root=_fake_proc(tmp_path, chrome=True)
        )


def test_restore_refuses_nonempty_target_without_force(tmp_path: Path) -> None:
    profile = _profile(tmp_path)
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    proc = _fake_proc(tmp_path)
    out = create_profile_backup(profile, backups, key, proc_root=proc, now=_NOW)
    target = tmp_path / "r"
    restore_profile_backup(out, target, key, proc_root=proc)
    with pytest.raises(RunnerError, match="--force"):
        restore_profile_backup(out, target, key, proc_root=proc)
    restore_profile_backup(out, target, key, proc_root=proc, force=True)  # ok with force


def test_create_refuses_missing_profile(tmp_path: Path) -> None:
    with pytest.raises(RunnerError, match="no chromium profile"):
        create_profile_backup(
            tmp_path / "empty",
            tmp_path / "backups",
            Fernet.generate_key(),
            proc_root=_fake_proc(tmp_path),
        )


def test_chromium_running_detection(tmp_path: Path) -> None:
    assert backup_mod._chromium_running(_fake_proc(tmp_path, chrome=True)) is True
    assert backup_mod._chromium_running(_fake_proc(tmp_path)) is False
    assert backup_mod._chromium_running(str(tmp_path / "missing")) is False


def test_backup_includes_worker_profiles_but_never_values_json(tmp_path: Path) -> None:
    # B-68: chromium + chromium-w1 are backed up, values.json never
    import io
    import tarfile

    profile = _profile(tmp_path)  # has chromium/ + values.json
    worker = tmp_path / "profile" / "chromium-w1" / "Default"
    worker.mkdir(parents=True)
    (worker / "Cookies").write_bytes(b"worker-cookies")
    key = Fernet.generate_key()
    backups = tmp_path / "backups"
    out = create_profile_backup(profile, backups, key, proc_root=_fake_proc(tmp_path), now=_NOW)

    data = Fernet(key).decrypt(out.read_bytes())
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        names = tar.getnames()
    assert any(n.startswith("chromium/") for n in names)
    assert any(n.startswith("chromium-w1/") for n in names)
    assert not any("values.json" in n for n in names)

    target = tmp_path / "r"
    restore_profile_backup(out, target, key, proc_root=_fake_proc(tmp_path))
    assert (target / "chromium" / "Default" / "Cookies").read_bytes() == b"cookie-db"
    assert (target / "chromium-w1" / "Default" / "Cookies").read_bytes() == b"worker-cookies"
    assert not (target / "values.json").exists()

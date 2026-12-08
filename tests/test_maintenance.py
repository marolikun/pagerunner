from __future__ import annotations

import os
import time
from pathlib import Path

from pagerunner.config import load_settings
from pagerunner.maintenance import harden_artifact_dir, prune_artifacts

_DAY = 86_400


def _touch(path: Path, age_days: float, now: float) -> None:
    path.write_bytes(b"evidence")
    old = now - age_days * _DAY
    os.utime(path, (old, old))


def test_prune_deletes_only_old_matching_artifact_files(tmp_path: Path) -> None:
    now = time.time()
    old_shot = tmp_path / "job-old.png"
    new_shot = tmp_path / "job-new.jpg"
    old_extract = tmp_path / "job-old.extract.txt"
    old_video = tmp_path / "job-old.webm"
    not_artifact = tmp_path / "notes.txt"
    for path, age in (
        (old_shot, 100),
        (new_shot, 1),
        (old_extract, 100),
        (old_video, 95),
        (not_artifact, 100),
    ):
        _touch(path, age, now)
    # subdir (e.g. transient .video-tmp) must never be touched
    sub = tmp_path / ".video-tmp"
    sub.mkdir()
    _touch(sub / "inflight.webm", 100, now)

    deleted = prune_artifacts(tmp_path, 90, now=now)

    assert set(deleted) == {"job-old.png", "job-old.extract.txt", "job-old.webm"}
    assert not old_shot.exists()
    assert not old_extract.exists()
    assert not old_video.exists()
    assert new_shot.exists()  # too young
    assert not_artifact.exists()  # not an artifact name
    assert (sub / "inflight.webm").exists()  # subdir skipped


def test_prune_boundary_age_is_kept(tmp_path: Path) -> None:
    now = time.time()
    exactly = tmp_path / "job-edge.png"
    _touch(exactly, 90, now)  # mtime == cutoff -> kept (>= cutoff)
    assert prune_artifacts(tmp_path, 90, now=now) == []
    assert exactly.exists()


def test_prune_disabled_when_days_not_positive(tmp_path: Path) -> None:
    now = time.time()
    old = tmp_path / "job-old.png"
    _touch(old, 365, now)
    assert prune_artifacts(tmp_path, 0, now=now) == []
    assert prune_artifacts(tmp_path, -5, now=now) == []
    assert old.exists()


def test_prune_missing_dir_returns_empty(tmp_path: Path) -> None:
    assert prune_artifacts(tmp_path / "missing", 90) == []


def test_harden_artifact_dir_creates_and_sets_0700(tmp_path: Path) -> None:
    target = tmp_path / "a" / "artifacts"
    harden_artifact_dir(target)
    assert target.is_dir()
    assert (os.stat(target).st_mode & 0o777) == 0o700


def test_retention_days_env_parsing() -> None:
    assert load_settings(env={}).artifact_retention_days == 90
    assert (
        load_settings(env={"PAGE_RUNNER_ARTIFACT_RETENTION_DAYS": "7"}).artifact_retention_days == 7
    )
    assert (
        load_settings(env={"PAGE_RUNNER_ARTIFACT_RETENTION_DAYS": "0"}).artifact_retention_days == 0
    )

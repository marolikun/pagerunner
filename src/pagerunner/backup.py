from __future__ import annotations

import contextlib
import io
import logging
import os
import re
import tarfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .errors import RunnerError

logger = logging.getLogger("pagerunner")

# B-47 (G6 from azure-vs-pagerunner.md): encrypted backup of the persistent Chromium
# profile(s). Loss of a profile = consent banners and logins gone, bot-detection
# reputation reset. The backup is a tar.gz of ONLY the browser profile subdirs
# (`chromium`, and with B-22 concurrency also the `chromium-w<i>` worker profiles) —
# profile_dir also holds values.json (plaintext profile values) which must NEVER land
# in a backup — encrypted with the same Fernet vault key as the credential store
# (<credentials_store>.key), stored 0600 in the backup dir (0700).

PROFILE_SUBDIR = "chromium"
PROFILE_SUBDIR_GLOB = "chromium*"  # B-68: includes worker profiles chromium-w<i>
BACKUP_NAME_RE = re.compile(r"^profile-\d{8}T\d{6}Z\.tar\.gz\.enc$")


def _chromium_running(proc_root: str = "/proc") -> bool:
    """True when any process cmdline mentions chrome/chromium (procfs scan, no psutil).
    Used as the safety guard: never back up or restore a profile while a browser is
    running on it (never two browsers on one profile — the profile is locked/in use)."""
    root = Path(proc_root)
    if not root.is_dir():
        return False
    for entry in root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            continue
        if "chrome" in cmdline or "chromium" in cmdline:
            return True
    return False


def _harden_dir(path: Path) -> None:
    """mkdir + 0700, best-effort (never raises)."""
    try:
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
    except OSError as exc:
        logger.warning("cannot harden dir %s: %s", path, exc)


def _timestamp(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")


def create_profile_backup(
    profile_dir: Path,
    backup_dir: Path,
    key: bytes,
    *,
    proc_root: str = "/proc",
    now: datetime | None = None,
) -> Path:
    """Create `profile-<UTC-timestamp>.tar.gz.enc` in backup_dir containing ONLY
    <profile_dir>/chromium (tar.gz, then Fernet). Returns the backup path (0600).

    Raises RunnerError when a browser is running (profile in use) or the profile dir
    does not exist. The plaintext tar is a temp file (0600) inside backup_dir and is
    deleted after encryption — plaintext never leaves the 0700 dir.
    """
    if _chromium_running(proc_root):
        raise RunnerError(
            "a chromium process is running — stop the pagerunner service (or wait for the "
            "current job to finish) before backup/restore: never two browsers on one profile"
        )
    # B-68: back up ALL browser profile subdirs (chromium + chromium-w<i> workers),
    # never values.json or other files in profile_dir
    subdirs = sorted(p for p in profile_dir.glob(PROFILE_SUBDIR_GLOB) if p.is_dir())
    if not subdirs:
        raise RunnerError(f"no chromium profile at {profile_dir}/chromium* — nothing to back up")
    _harden_dir(backup_dir)
    stamp = _timestamp(now)
    out = backup_dir / f"profile-{stamp}.tar.gz.enc"
    tmp = backup_dir / f".tmp-{stamp}.tar.gz"
    try:
        # create the plaintext tar with 0600 from the start (os.open mode) — it must
        # never be world-readable, even for the seconds before the chmod below
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            for sub in subdirs:
                tar.add(sub, arcname=sub.name)
        encrypted = Fernet(key).encrypt(tmp.read_bytes())
        out.write_bytes(encrypted)
        os.chmod(out, 0o600)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
    logger.info("profile backup created: %s (%d bytes)", out, out.stat().st_size)
    return out


def list_backups(backup_dir: Path) -> list[Path]:
    """All profile backups in backup_dir, newest first (timestamp is in the name)."""
    if not backup_dir.is_dir():
        return []
    return sorted(
        (p for p in backup_dir.iterdir() if p.is_file() and BACKUP_NAME_RE.match(p.name)),
        key=lambda p: p.name,
        reverse=True,
    )


def prune_backups(backup_dir: Path, keep: int) -> list[str]:
    """Delete all but the newest ``keep`` backups. ``keep <= 0`` disables pruning.
    Returns deleted file names. Best-effort, never raises on individual files."""
    if keep <= 0:
        return []
    backups = list_backups(backup_dir)
    deleted: list[str] = []
    for old in backups[keep:]:
        try:
            old.unlink()
            deleted.append(old.name)
            logger.info("profile backup pruned: %s", old.name)
        except OSError as exc:
            logger.warning("cannot prune backup %s: %s", old, exc)
    return deleted


def restore_profile_backup(
    backup_file: Path,
    target_dir: Path,
    key: bytes,
    *,
    proc_root: str = "/proc",
    force: bool = False,
) -> Path:
    """Decrypt + extract a profile backup into ``target_dir`` (creates
    ``target_dir/chromium``). Returns that path.

    Refuses when a browser is running (profile in use) or when
    ``target_dir/chromium`` already exists and is non-empty unless ``force``.
    Extraction uses tarfile's ``data`` filter (no absolute paths / traversal).
    """
    if _chromium_running(proc_root):
        raise RunnerError(
            "a chromium process is running — stop the pagerunner service before restore: "
            "never two browsers on one profile"
        )
    # B-68: refuse when ANY existing profile subdir (chromium, chromium-w<i>) is non-empty
    existing = [p for p in target_dir.glob(PROFILE_SUBDIR_GLOB) if p.is_dir() and any(p.iterdir())]
    if existing and not force:
        names = ", ".join(p.name for p in existing)
        raise RunnerError(
            f"{names} already exist and are non-empty — pass --force to overwrite "
            "(stop the pagerunner service first)"
        )
    try:
        data = Fernet(key).decrypt(backup_file.read_bytes())
    except InvalidToken as exc:
        raise RunnerError(
            f"cannot decrypt {backup_file.name} — wrong vault key or corrupted file"
        ) from exc
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        tar.extractall(target_dir, filter="data")
    logger.info("profile restored from %s into %s", backup_file.name, target_dir)
    return target_dir / PROFILE_SUBDIR

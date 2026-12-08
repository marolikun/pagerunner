from __future__ import annotations

import logging
import re
import time
from pathlib import Path

logger = logging.getLogger("pagerunner")

# B-44 evidence retention (G1 from the Azure comparison): artifacts are named
# <job_id>.<ext> with job_id matching REF_NAME_PATTERN (sanitized the same way in the
# runner). Only these files are pruned — everything else in artifact_dir is left alone,
# and subdirectories (e.g. the transient .video-tmp) are never touched, so a prune can
# never race a running job's in-flight video.
_ARTIFACT_NAME = re.compile(r"^[A-Za-z0-9_-]+(\.(png|jpg|jpeg|webm)|(\.extract\.txt))$")

_SECONDS_PER_DAY = 86_400


def harden_artifact_dir(artifact_dir: Path) -> None:
    """B-66: artifact_dir 0700 — evidence (screenshots/videos/extracts) can contain
    sensitive page content (e.g. router config after a C2 login). Best-effort, never
    raises (e.g. on filesystems without chmod support)."""
    try:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        artifact_dir.chmod(0o700)
    except OSError as exc:
        logger.warning("cannot harden artifact_dir %s: %s", artifact_dir, exc)


def prune_artifacts(
    artifact_dir: Path,
    retention_days: int,
    *,
    now: float | None = None,
) -> list[str]:
    """Delete artifact files in ``artifact_dir`` older than ``retention_days`` days.

    Returns the deleted paths (names only, no content). ``retention_days <= 0`` disables
    pruning (returns []). Missing dir -> []. Best-effort: a file that cannot be stat'ed
    or deleted is skipped with a warning, never raises — the timer must not fail the
    service. Only regular files directly in ``artifact_dir`` whose name matches the
    artifact pattern are considered; subdirs are skipped entirely.
    """
    if retention_days <= 0:
        return []
    if not artifact_dir.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - retention_days * _SECONDS_PER_DAY
    deleted: list[str] = []
    for entry in sorted(artifact_dir.iterdir()):
        if not entry.is_file() or not _ARTIFACT_NAME.match(entry.name):
            continue
        try:
            if entry.stat().st_mtime >= cutoff:
                continue
            entry.unlink()
        except OSError as exc:
            logger.warning("artifact prune: cannot remove %s: %s", entry, exc)
            continue
        deleted.append(entry.name)
        logger.info("artifact prune: removed %s (older than %d days)", entry.name, retention_days)
    if deleted:
        logger.info(
            "artifact prune: %d file(s) older than %d days removed from %s",
            len(deleted),
            retention_days,
            artifact_dir,
        )
    return deleted

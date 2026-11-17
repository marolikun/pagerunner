from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pagerunner.models.result import Result
from pagerunner.runner import maybe_skip_duplicate
from pagerunner.session.state import ProcessedJobs


def _result(job_id: str, status: Literal["success", "failed"]) -> Result:
    now = datetime.now(UTC)
    return Result(job_id=job_id, status=status, started_at=now, finished_at=now)


def test_record_and_lookup_terminal_only(tmp_path: Path) -> None:
    processed = ProcessedJobs(tmp_path / "state")
    processed.record(_result("ok-1", "success"))
    processed.record(_result("bad-1", "failed"))
    assert processed.lookup("ok-1") is not None
    assert processed.lookup("bad-1") is None
    assert processed.lookup("unknown") is None


def test_maybe_skip_duplicate(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    ProcessedJobs(state_dir).record(_result("dup-1", "success"))
    assert maybe_skip_duplicate({"job_id": "dup-1"}, state_dir) is not None
    assert maybe_skip_duplicate({"job_id": "other"}, state_dir) is None
    assert maybe_skip_duplicate({}, state_dir) is None


def test_state_files_are_private(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    ProcessedJobs(state_dir).record(_result("x", "success"))
    assert stat.S_IMODE(os.stat(state_dir).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(state_dir / "processed.json").st_mode) == 0o600

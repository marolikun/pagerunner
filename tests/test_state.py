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


def test_processed_jobs_record_is_thread_safe(tmp_path: Path) -> None:
    # B-22: with max_concurrency > 1 several workers record concurrently — the
    # load-modify-write of processed.json must not lose entries
    import json
    import threading

    store = ProcessedJobs(tmp_path / "state")
    results = [
        Result(
            job_id=f"j-{i}",
            status="success",
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        for i in range(50)
    ]
    threads = [threading.Thread(target=store.record, args=(r,)) for r in results]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    data = json.loads((tmp_path / "state" / "processed.json").read_text(encoding="utf-8"))
    assert len(data) == 50
    assert all(store.lookup(f"j-{i}") is not None for i in range(50))

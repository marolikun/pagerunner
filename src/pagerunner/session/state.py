from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from ..models.result import Result

logger = logging.getLogger("pagerunner.state")

_TERMINAL_STATUSES = frozenset({"success", "stage_b_required"})
_MAX_ENTRIES = 1000


class ProcessedJobs:
    """Idempotency store: terminal results per job_id, so a re-delivered job is not run twice."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._file = directory / "processed.json"
        # B-22: with max_concurrency > 1 several worker threads record concurrently —
        # the load-modify-write of processed.json must be serialized (write itself is
        # already atomic via tmp+replace)
        self._lock = threading.Lock()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self._file.exists():
            return {}
        data: Any = json.loads(self._file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def lookup(self, job_id: str) -> Result | None:
        entry = self._load().get(job_id)
        if entry is None:
            return None
        result = Result.model_validate(entry)
        if result.status in _TERMINAL_STATUSES:
            return result
        return None

    def record(self, result: Result) -> None:
        if result.status not in _TERMINAL_STATUSES:
            return
        # B-22: serialize the whole load-modify-write across worker threads
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            os.chmod(self.directory, 0o700)
            entries = self._load()
            entries[result.job_id] = result.model_dump(mode="json")
            while len(entries) > _MAX_ENTRIES:
                oldest = next(iter(entries))
                del entries[oldest]
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps(entries), encoding="utf-8")
            tmp.replace(self._file)
            os.chmod(self._file, 0o600)
        logger.info("recorded processed job", extra={"job_id": result.job_id})

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger("pagerunner.state")

# B-27: keep at most this many per-host timestamps (oldest dropped)
_MAX_HOST_ENTRIES = 1000


class PolitenessTracker:
    """B-27 good-citizen pacing: minimum delay between job starts, globally
    (``min_job_delay_s``) and per target host (``per_host_delay_s``).

    State lives in ``<state_dir>/politeness.json`` (0600 in a 0700 dir) so the pacing
    survives restarts. With ``max_concurrency > 1`` (B-22) several worker threads call
    :meth:`acquire_turn` concurrently — the whole check-wait-mark cycle is serialized by
    one lock and the write is atomic (tmp + replace), so two workers can never start
    "simultaneously" past the same deadline.
    """

    def __init__(self, state_dir: Path) -> None:
        self._dir = state_dir
        self._file = state_dir / "politeness.json"
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        if not self._file.exists():
            return {}
        data: Any = json.loads(self._file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}

    def acquire_turn(
        self,
        host: str | None,
        *,
        min_job_delay_s: float,
        per_host_delay_s: float,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
    ) -> float:
        """Wait until politeness allows starting a job for ``host``, then mark the start.

        Returns the seconds actually waited (0.0 when both delays are off or satisfied).
        """
        with self._lock:
            data = self._load()
            t = now()
            wait = 0.0
            last = data.get("last_started")
            if min_job_delay_s > 0 and isinstance(last, (int, float)):
                wait = max(wait, min_job_delay_s - (t - float(last)))
            hosts = data.get("hosts")
            hosts = hosts if isinstance(hosts, dict) else {}
            if host and per_host_delay_s > 0:
                last_host = hosts.get(host)
                if isinstance(last_host, (int, float)):
                    wait = max(wait, per_host_delay_s - (t - float(last_host)))
            if wait > 0:
                sleep(wait)
                t = now()
                wait = max(0.0, wait)
            data["last_started"] = t
            if host:
                hosts[host] = t
                # cap the host map: drop the oldest entries
                if len(hosts) > _MAX_HOST_ENTRIES:
                    hosts = dict(sorted(hosts.items(), key=lambda kv: kv[1])[-_MAX_HOST_ENTRIES:])
                data["hosts"] = hosts
            self._dir.mkdir(parents=True, exist_ok=True)
            os.chmod(self._dir, 0o700)
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(self._file)
            os.chmod(self._file, 0o600)
            return wait

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from pagerunner.config import load_settings
from pagerunner.politeness import PolitenessTracker


class FakeClock:
    """Deterministic clock + sleep for politeness tests: sleep advances the clock."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.t = start
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds


def test_no_delays_returns_zero_and_persists(tmp_path: Path) -> None:
    clock = FakeClock()
    tracker = PolitenessTracker(tmp_path / "state")
    waited = tracker.acquire_turn(
        "example.com", min_job_delay_s=0.0, per_host_delay_s=0.0, sleep=clock.sleep, now=clock.now
    )
    assert waited == 0.0
    assert clock.slept == []
    data = json.loads((tmp_path / "state" / "politeness.json").read_text(encoding="utf-8"))
    assert data["hosts"]["example.com"] == pytest.approx(1_000.0)
    assert (tmp_path / "state").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "state" / "politeness.json").stat().st_mode & 0o777 == 0o600


def test_global_min_delay_between_jobs(tmp_path: Path) -> None:
    clock = FakeClock()
    tracker = PolitenessTracker(tmp_path / "state")
    kw: dict[str, Any] = dict(
        min_job_delay_s=5.0, per_host_delay_s=0.0, sleep=clock.sleep, now=clock.now
    )
    assert tracker.acquire_turn("a.example", **kw) == 0.0
    # 2s later: must wait the remaining 3s
    clock.t += 2.0
    assert tracker.acquire_turn("b.example", **kw) == pytest.approx(3.0)
    assert clock.slept == [3.0]


def test_per_host_delay_only_same_host(tmp_path: Path) -> None:
    clock = FakeClock()
    tracker = PolitenessTracker(tmp_path / "state")
    kw: dict[str, Any] = dict(
        min_job_delay_s=0.0, per_host_delay_s=10.0, sleep=clock.sleep, now=clock.now
    )
    assert tracker.acquire_turn("router.local", **kw) == 0.0
    clock.t += 4.0
    # different host: no wait
    assert tracker.acquire_turn("other.local", **kw) == 0.0
    # same host: remaining 6s
    assert tracker.acquire_turn("router.local", **kw) == pytest.approx(6.0)


def test_state_survives_restart(tmp_path: Path) -> None:
    clock = FakeClock()
    state = tmp_path / "state"
    kw: dict[str, Any] = dict(
        min_job_delay_s=0.0, per_host_delay_s=30.0, sleep=clock.sleep, now=clock.now
    )
    PolitenessTracker(state).acquire_turn("router.local", **kw)
    clock.t += 5.0
    # "restart": new tracker instance on the same dir
    waited = PolitenessTracker(state).acquire_turn("router.local", **kw)
    assert waited == pytest.approx(25.0)


def test_host_map_is_capped(tmp_path: Path) -> None:
    clock = FakeClock()
    tracker = PolitenessTracker(tmp_path / "state")
    kw: dict[str, Any] = dict(
        min_job_delay_s=0.0, per_host_delay_s=0.0, sleep=clock.sleep, now=clock.now
    )
    for i in range(1100):
        clock.t += 1.0
        tracker.acquire_turn(f"h{i}.example", **kw)
    data = json.loads((tmp_path / "state" / "politeness.json").read_text(encoding="utf-8"))
    assert len(data["hosts"]) <= 1000


def test_threaded_acquire_is_serialized(tmp_path: Path) -> None:
    # real clock/sleep: 5 threads, global delay 0.05s -> last start >= 4*0.05s after first
    tracker = PolitenessTracker(tmp_path / "state")
    starts: list[float] = []
    lock = threading.Lock()

    def worker() -> None:
        tracker.acquire_turn("h.example", min_job_delay_s=0.05, per_host_delay_s=0.0)
        with lock:
            starts.append(time.time())

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max(starts) - min(starts) >= 0.19  # ~4 * 0.05s


def test_settings_parse_politeness_env() -> None:
    settings = load_settings(
        env={"PAGE_RUNNER_MIN_JOB_DELAY_S": "2.5", "PAGE_RUNNER_PER_HOST_DELAY_S": "60"}
    )
    assert settings.min_job_delay_s == 2.5
    assert settings.per_host_delay_s == 60.0
    defaults = load_settings(env={})
    assert defaults.min_job_delay_s == 0.0
    assert defaults.per_host_delay_s == 0.0


def test_settings_reject_negative_delay() -> None:
    with pytest.raises(ValueError, match="delay"):
        load_settings(env={"PAGE_RUNNER_MIN_JOB_DELAY_S": "-1"})

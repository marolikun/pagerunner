from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any

from . import __version__
from .config import Settings, load_settings
from .errors import RunnerError
from .health import HealthServer, HealthState
from .inbound.poller import JobPoller
from .logging_config import configure_logging
from .report.reporter import report_result
from .runner import run_job

logger = logging.getLogger("pagerunner")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pagerunner",
        description="Outbound-only local browser-automation runner (Playwright/Chromium).",
    )
    parser.add_argument(
        "--job-file",
        type=Path,
        default=None,
        help="run a single job from a local JSON file, report it, then exit",
    )
    parser.add_argument("--env-file", type=Path, default=None, help="optional dotenv file")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    settings = load_settings(env_file=args.env_file)
    if args.job_file is not None:
        raw: Any = json.loads(args.job_file.read_text(encoding="utf-8"))
        result = run_job(raw, settings)
        report_result(result, settings)
        print(result.model_dump_json(indent=2))
        return 0 if result.status == "success" else 1
    return _run_daemon(settings)


def _run_daemon(settings: Settings) -> int:
    state = HealthState()
    health = HealthServer(settings, state)
    health.start()
    poller = JobPoller(settings)
    stop = threading.Event()

    def _handle_signal(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    logger.info("pagerunner started", extra={"version": __version__})
    backoff = settings.poll_interval_s
    try:
        while not stop.is_set():
            try:
                raw = poller.poll()
            except RunnerError as exc:
                logger.warning("job poll failed: %s", exc)
                stop.wait(backoff)
                backoff = min(backoff * 2, 60.0)
                continue
            with state.lock:
                state.last_poll = datetime.now(UTC)
            backoff = settings.poll_interval_s
            if raw is None:
                stop.wait(settings.poll_interval_s)
                continue
            result = run_job(raw, settings)
            with state.lock:
                state.jobs_processed += 1
            if result.error is not None:
                logger.warning(
                    "job finished with %s", result.error.taxonomy, extra={"job_id": result.job_id}
                )
            else:
                logger.info("job succeeded", extra={"job_id": result.job_id})
            try:
                report_result(result, settings)
            except RunnerError as exc:
                logger.warning("result report failed: %s", exc)
    finally:
        health.stop()
    logger.info("pagerunner stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

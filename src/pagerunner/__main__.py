from __future__ import annotations

import argparse
import getpass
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
from .models.result import Result
from .report.outbox import ResultOutbox, deliver
from .runner import maybe_skip_duplicate, run_job
from .session.credentials import CredentialStore
from .session.profile import ProfileStore
from .session.state import ProcessedJobs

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
    sub = parser.add_subparsers(dest="command")
    cred = sub.add_parser(
        "credentials",
        help="manage the local encrypted credential store (values are never printed or logged)",
    )
    cred_actions = cred.add_subparsers(dest="action", required=True)
    p_set = cred_actions.add_parser("set", help="add/update a credential (interactive, no echo)")
    p_set.add_argument("ref")
    p_del = cred_actions.add_parser("delete", help="delete a credential")
    p_del.add_argument("ref")
    cred_actions.add_parser("list", help="list credential refs (names only)")
    prof = sub.add_parser(
        "profile",
        help="manage the local profile value store (values are never printed or logged; "
        "jobs reference them by name via value_ref)",
    )
    prof_actions = prof.add_subparsers(dest="action", required=True)
    p_set = prof_actions.add_parser("set", help="add/update a profile value (interactive, no echo)")
    p_set.add_argument("ref", help="value_ref name, e.g. 'name', 'email', 'phone'")
    p_del = prof_actions.add_parser("delete", help="delete a profile value")
    p_del.add_argument("ref")
    prof_actions.add_parser("list", help="list profile value refs (names only, never values)")
    return parser


def _handle_credentials(args: argparse.Namespace, settings: Settings) -> int:
    store = CredentialStore(settings.credentials_store)
    if args.action == "list":
        for ref in store.list_refs():
            print(ref)
        return 0
    if args.action == "set":
        username = input("username: ")
        password = getpass.getpass("password: ")
        store.set(args.ref, username, password)
        print(f"stored credential ref '{args.ref}' (value not displayed)")
        return 0
    if args.action == "delete":
        if store.delete(args.ref):
            print(f"deleted credential ref '{args.ref}'")
            return 0
        print(f"unknown credential ref '{args.ref}'", file=sys.stderr)
        return 1
    return 2


def _handle_profile(args: argparse.Namespace, settings: Settings) -> int:
    store = ProfileStore(settings.profile_dir)
    if args.action == "list":
        for ref in store.list_refs():
            print(ref)
        return 0
    if args.action == "set":
        value = getpass.getpass(f"value for '{args.ref}' (no echo): ")
        store.set_value(args.ref, value)
        print(f"stored profile ref '{args.ref}' (value not displayed)")
        return 0
    if args.action == "delete":
        if store.delete(args.ref):
            print(f"deleted profile ref '{args.ref}'")
            return 0
        print(f"unknown profile ref '{args.ref}'", file=sys.stderr)
        return 1
    return 2


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    settings = load_settings(env_file=args.env_file)
    if args.command == "credentials":
        return _handle_credentials(args, settings)
    if args.command == "profile":
        return _handle_profile(args, settings)
    if args.job_file is not None:
        raw: Any = json.loads(args.job_file.read_text(encoding="utf-8"))
        result = _execute_once(raw, settings)
        print(result.model_dump_json(indent=2))
        return 0 if result.status == "success" else 1
    return _run_daemon(settings)


def _execute_once(raw: dict[str, Any], settings: Settings) -> Result:
    outbox = ResultOutbox(settings.outbox_dir)
    processed = ProcessedJobs(settings.state_dir)
    cached = maybe_skip_duplicate(raw, settings.state_dir)
    if cached is not None:
        logger.info("duplicate job skipped", extra={"job_id": cached.job_id})
        result = cached
    else:
        result = run_job(raw, settings)
        processed.record(result)
    deliver(result, settings, outbox)
    outbox.flush(settings)
    return result


def _flush_outbox(settings: Settings, outbox: ResultOutbox, state: HealthState) -> None:
    flushed = outbox.flush(settings)
    if flushed:
        logger.info("outbox flushed", extra={"sent": flushed})
    with state.lock:
        state.outbox_pending = len(outbox.pending())


def _result_log_extra(result: Result) -> dict[str, Any]:
    """Structured log fields for the terminal job log line — includes final_url/screenshot so
    the outcome is fully visible via journalctl on the Pi (no cloud read-back needed)."""
    extra: dict[str, Any] = {
        "job_id": result.job_id,
        "status": result.status,
        "final_url": result.final_url,
        "screenshot": result.screenshot,
    }
    if result.error is not None:
        extra["error"] = result.error.message
    return extra


def _run_daemon(settings: Settings) -> int:
    state = HealthState()
    health = HealthServer(settings, state)
    health.start()
    poller = JobPoller(settings)
    outbox = ResultOutbox(settings.outbox_dir)
    processed = ProcessedJobs(settings.state_dir)
    stop = threading.Event()

    def _handle_signal(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    logger.info("pagerunner started", extra={"version": __version__})
    _flush_outbox(settings, outbox, state)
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
                _flush_outbox(settings, outbox, state)
                stop.wait(settings.poll_interval_s)
                continue
            cached = maybe_skip_duplicate(raw, settings.state_dir)
            if cached is not None:
                result = cached
                logger.info("duplicate job skipped", extra={"job_id": result.job_id})
            else:
                result = run_job(raw, settings)
                processed.record(result)
            with state.lock:
                state.jobs_processed += 1
            outcome = deliver(result, settings, outbox)
            if outcome == "spooled":
                logger.warning("result spooled to outbox", extra={"job_id": result.job_id})
            _flush_outbox(settings, outbox, state)
            if result.error is not None:
                logger.warning(
                    "job finished with %s", result.error.taxonomy, extra=_result_log_extra(result)
                )
            else:
                logger.info("job succeeded", extra=_result_log_extra(result))
    finally:
        health.stop()
    logger.info("pagerunner stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

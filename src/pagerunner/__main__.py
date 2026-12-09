from __future__ import annotations

import argparse
import getpass
import json
import logging
import re
import signal
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import FrameType
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .backup import create_profile_backup, list_backups, prune_backups, restore_profile_backup
from .config import Settings, load_settings
from .errors import RunnerError
from .health import HealthServer, HealthState
from .inbound.poller import JobPoller
from .logging_config import configure_logging
from .maintenance import prune_artifacts
from .models.job import REF_NAME_PATTERN
from .models.result import Result
from .politeness import PolitenessTracker
from .report.outbox import ResultOutbox, deliver
from .runner import maybe_skip_duplicate, run_job
from .session.credentials import CredentialStore, load_or_create_vault_key, vault_key_path
from .session.profile import STANDARD_VALUE_REFS, ProfileStore
from .session.site_credentials import SiteCredentialStore
from .session.site_profiles import SiteProfileStore
from .session.state import ProcessedJobs

logger = logging.getLogger("pagerunner")


def _check_ref_name(ref: str) -> bool:
    """B-55: refs must match the same pattern as the job schema (REF_NAME_PATTERN), so a
    ref stored via the CLI can always be referenced from a job (e.g. "192.168.0.17" with
    dots is rejected here instead of being storable but unusable)."""
    return re.fullmatch(REF_NAME_PATTERN, ref) is not None


def _reject_invalid_ref(ref: str) -> int:
    print(
        f"invalid ref {ref!r}: must match {REF_NAME_PATTERN} (same rule as the job schema)",
        file=sys.stderr,
    )
    return 2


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
    p_set.add_argument(
        "--allow-host",
        action="append",
        default=None,
        metavar="HOST",
        help="B-46: restrict this credential to HOST (repeatable; default: all hosts '*')",
    )
    p_del = cred_actions.add_parser("delete", help="delete a credential")
    p_del.add_argument("ref")
    cred_actions.add_parser("list", help="list credential refs (names only)")
    cred_actions.add_parser(
        "hosts", help="B-46: list credential refs with their allowed hosts (names only)"
    )
    prof = sub.add_parser(
        "profile",
        help="manage the local profile value store (values are never printed or logged; "
        "jobs reference them by name via value_ref)",
    )
    prof_actions = prof.add_subparsers(dest="action", required=True)
    p_set = prof_actions.add_parser("set", help="add/update a profile value (interactive, no echo)")
    p_set.add_argument("ref", help="value_ref name, e.g. 'name', 'email', 'phone'")
    p_set.add_argument(
        "--allow-host",
        action="append",
        default=None,
        metavar="HOST",
        help="B-46: restrict this value_ref to HOST (repeatable; default: all hosts '*')",
    )
    p_del = prof_actions.add_parser("delete", help="delete a profile value")
    p_del.add_argument("ref")
    prof_actions.add_parser("list", help="list profile value refs (names only, never values)")
    prof_actions.add_parser(
        "hosts", help="B-46: list profile value refs with their allowed hosts (names only)"
    )
    sp = sub.add_parser(
        "siteprofile",
        help="manage site profile mappings (B-30): profile -> host -> logical field -> vault "
        "ref. Names only — values stay in the vault and are never printed or logged",
    )
    sp_actions = sp.add_subparsers(dest="action", required=True)
    sp_set = sp_actions.add_parser("set", help="map a logical field to a vault ref")
    sp_set.add_argument("profile", help="site profile name, e.g. 'privat', 'arbeit'")
    sp_set.add_argument("host", help='host, e.g. "rp-online.de", or "default"')
    sp_set.add_argument("logical", help="logical field name used in jobs, e.g. 'email'")
    sp_set.add_argument("ref", help="vault value_ref, e.g. 'email_work'")
    sp_del = sp_actions.add_parser("delete", help="remove a mapping")
    sp_del.add_argument("profile")
    sp_del.add_argument("host")
    sp_del.add_argument("logical")
    sp_actions.add_parser("list", help="list site profiles and mappings (names only)")
    sp_init = sp_actions.add_parser(
        "init",
        help="B-61: one-shot host setup — prompts for each field (no echo), creates the "
        "vault refs with host scoping and writes the site-profile mapping itself",
    )
    sp_init.add_argument("host", help='host to set up, e.g. "campact.de"')
    sp_init.add_argument(
        "--profile",
        default=None,
        help="site profile name (default: first host label, e.g. 'campact')",
    )
    sp_init.add_argument(
        "--fields",
        default=None,
        help="comma-separated logical fields to prompt for (default: all standard fields)",
    )
    sp_init.add_argument(
        "--login",
        action="store_true",
        help="also set up a login credential for the host (username+password, no echo) "
        "and the host -> credential_ref mapping",
    )
    sc = sub.add_parser(
        "sitecredential",
        help="manage host -> credential_ref mappings (B-49): a job may omit "
        "auth.credential_ref and the runner resolves it from the job URL's host. "
        "Names only \u2014 values stay in the encrypted credential store",
    )
    sc_actions = sc.add_subparsers(dest="action", required=True)
    sc_set = sc_actions.add_parser("set", help="map a host (or 'default') to a credential_ref")
    sc_set.add_argument("host", help='host, e.g. "192.168.0.17", "fritz.box", or "default"')
    sc_set.add_argument("ref", help="credential_ref in the encrypted store, e.g. 'switch_17'")
    sc_del = sc_actions.add_parser("delete", help="remove a host mapping")
    sc_del.add_argument("host")
    sc_actions.add_parser("list", help="list host -> credential_ref mappings (names only)")
    art = sub.add_parser("artifacts", help="artifact maintenance (retention B-44, perms B-66)")
    art_actions = art.add_subparsers(dest="action", required=True)
    p_prune = art_actions.add_parser(
        "prune", help="delete evidence artifacts older than the retention (B-44)"
    )
    p_prune.add_argument(
        "--days",
        type=int,
        default=None,
        help="override PAGE_RUNNER_ARTIFACT_RETENTION_DAYS (0 = prune nothing)",
    )
    pb = sub.add_parser("profilebackup", help="encrypted Chromium-profile backups (B-47)")
    pb_actions = pb.add_subparsers(dest="action", required=True)
    pb_actions.add_parser("create", help="create a backup now, then prune to the keep count")
    pb_actions.add_parser("list", help="list backups, newest first")
    p_pb_prune = pb_actions.add_parser("prune", help="keep only the newest N backups")
    p_pb_prune.add_argument(
        "--keep",
        type=int,
        default=None,
        help="override PAGE_RUNNER_PROFILE_BACKUP_KEEP (0 = keep all)",
    )
    p_pb_restore = pb_actions.add_parser(
        "restore", help="restore a backup — stop the pagerunner service first!"
    )
    p_pb_restore.add_argument("file", type=Path, help="backup file (see 'list')")
    p_pb_restore.add_argument(
        "--into", type=Path, default=None, help="target dir (default: the profile_dir)"
    )
    p_pb_restore.add_argument(
        "--force", action="store_true", help="overwrite a non-empty existing chromium dir"
    )
    return parser


def _handle_artifacts(args: argparse.Namespace, settings: Settings) -> int:
    if args.action == "prune":
        # B-44: retention prune; names only in the output, never file content
        days = args.days if args.days is not None else settings.artifact_retention_days
        deleted = prune_artifacts(settings.artifact_dir, days)
        print(
            f"pruned {len(deleted)} artifact(s) older than {days} day(s) "
            f"from {settings.artifact_dir}"
        )
        for name in deleted:
            print(f"  - {name}")
        return 0
    return 2


def _handle_profilebackup(args: argparse.Namespace, settings: Settings) -> int:
    # B-47: same Fernet vault key as the credential store; backups contain ONLY the
    # chromium profile (never values.json / credentials) and are 0600 in a 0700 dir
    key = load_or_create_vault_key(vault_key_path(settings.credentials_store))
    backup_dir = settings.resolved_profile_backup_dir()
    if args.action == "create":
        try:
            out = create_profile_backup(settings.profile_dir, backup_dir, key)
        except RunnerError as exc:
            print(f"error: {exc.message}", file=sys.stderr)
            return 1
        prune_backups(backup_dir, settings.profile_backup_keep)
        print(f"created {out}")
        return 0
    if args.action == "list":
        for path in list_backups(backup_dir):
            print(f"{path.name}\t{path.stat().st_size} bytes")
        return 0
    if args.action == "prune":
        keep = args.keep if args.keep is not None else settings.profile_backup_keep
        deleted = prune_backups(backup_dir, keep)
        print(f"pruned {len(deleted)} backup(s), keeping newest {keep}")
        for name in deleted:
            print(f"  - {name}")
        return 0
    if args.action == "restore":
        try:
            target = restore_profile_backup(
                args.file, args.into or settings.profile_dir, key, force=args.force
            )
        except RunnerError as exc:
            print(f"error: {exc.message}", file=sys.stderr)
            return 1
        print(f"restored into {target} — start the pagerunner service now")
        return 0
    return 2


def _handle_credentials(args: argparse.Namespace, settings: Settings) -> int:
    if args.action in ("set", "delete") and not _check_ref_name(args.ref):
        return _reject_invalid_ref(args.ref)
    store = CredentialStore(settings.credentials_store)
    if args.action == "list":
        for ref in store.list_refs():
            print(ref)
        return 0
    if args.action == "hosts":
        for ref, hosts in sorted(store.list_entries().items()):
            print(f"{ref}\t{','.join(hosts)}")
        return 0
    if args.action == "set":
        username = input("username: ")
        password = getpass.getpass("password: ")
        store.set(args.ref, username, password, allowed_hosts=args.allow_host)
        print(f"stored credential ref '{args.ref}' (value not displayed)")
        if args.allow_host:
            print(f"  allowed_hosts: {','.join(args.allow_host)}")
        return 0
    if args.action == "delete":
        if store.delete(args.ref):
            print(f"deleted credential ref '{args.ref}'")
            return 0
        print(f"unknown credential ref '{args.ref}'", file=sys.stderr)
        return 1
    return 2


def _handle_profile(args: argparse.Namespace, settings: Settings) -> int:
    if args.action in ("set", "delete") and not _check_ref_name(args.ref):
        return _reject_invalid_ref(args.ref)
    store = ProfileStore(settings.profile_dir)
    if args.action == "list":
        for ref in store.list_refs():
            print(ref)
        return 0
    if args.action == "hosts":
        for ref in store.list_refs():
            print(f"{ref}\t{','.join(store.allowed_hosts(ref) or ['*'])}")
        return 0
    if args.action == "set":
        value = getpass.getpass(f"value for '{args.ref}' (no echo): ")
        store.set_value(args.ref, value, allowed_hosts=args.allow_host)
        print(f"stored profile ref '{args.ref}' (value not displayed)")
        if args.allow_host:
            print(f"  allowed_hosts: {','.join(args.allow_host)}")
        return 0
    if args.action == "delete":
        if store.delete(args.ref):
            print(f"deleted profile ref '{args.ref}'")
            return 0
        print(f"unknown profile ref '{args.ref}'", file=sys.stderr)
        return 1
    return 2


def _default_profile_name(host: str) -> str:
    """B-61: derive a REF_NAME_PATTERN-safe profile name from the host's first label."""
    label = re.sub(r"[^A-Za-z0-9_-]", "_", host.split(".")[0]) or "site"
    return label[:64]


def _handle_siteprofile_init(args: argparse.Namespace, settings: Settings) -> int:
    """B-61: one-shot host setup. Prompts for the chosen standard fields (no echo), creates
    the vault refs scoped to the host (never narrowing an existing global ref) and writes
    the site-profile mapping. Values are never printed. Optional --login also creates the
    credential ref and the host -> credential_ref mapping (B-49)."""
    host = args.host.strip().lower()
    if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", host) or ".." in host:
        print(f"invalid host {args.host!r}", file=sys.stderr)
        return 2
    profile = args.profile or _default_profile_name(host)
    if not _check_ref_name(profile):
        return _reject_invalid_ref(profile)
    fields = (
        [f.strip() for f in args.fields.split(",") if f.strip()]
        if args.fields
        else list(STANDARD_VALUE_REFS)
    )
    unknown = [f for f in fields if f not in STANDARD_VALUE_REFS]
    if unknown:
        print(
            f"unknown field(s) {unknown}; known: {', '.join(STANDARD_VALUE_REFS)}",
            file=sys.stderr,
        )
        return 2
    values = ProfileStore(settings.profile_dir)
    mappings = SiteProfileStore(settings.profile_dir)
    touched: list[str] = []
    for logical in fields:
        value = getpass.getpass(
            f"{logical} ({STANDARD_VALUE_REFS[logical]}) — leer = überspringen: "
        )
        if not value:
            if values.allowed_hosts(logical) is not None:
                values.add_allowed_host(logical, host)
                print(f"{logical}: vorhandener Ref, Host {host} ergänzt (Wert unverändert)")
            continue
        existing = values.allowed_hosts(logical)
        if existing is None:
            hosts = [host]
        elif existing == ["*"]:
            hosts = ["*"]  # global value stays global — never narrow on init
        elif host in existing:
            hosts = existing
        else:
            hosts = [*existing, host]
        values.set_value(logical, value, allowed_hosts=hosts)
        mappings.set_mapping(profile, host, logical, logical)
        touched.append(logical)
    if touched:
        print(f"Profil '{profile}' für {host} eingerichtet: {', '.join(touched)} (nur Namen)")
    else:
        print(f"nichts neu eingegeben; Profil '{profile}' für {host} besteht ggf. schon")
    if args.login:
        cred_ref = re.sub(r"[^A-Za-z0-9_-]", "_", host)[:64]
        username = input("username: ")
        password = getpass.getpass("password: ")
        creds = CredentialStore(settings.credentials_store)
        creds.set(cred_ref, username, password, allowed_hosts=[host])
        SiteCredentialStore(settings.profile_dir).set_mapping(host, cred_ref)
        print(f"Login-Credential '{cred_ref}' für {host} eingerichtet (nur Namen)")
    print(f'Jobs: "profile": "{profile}", value_ref = logischer Feldname (Aliase ok)')
    return 0


def _handle_siteprofile(args: argparse.Namespace, settings: Settings) -> int:
    if args.action == "init":
        return _handle_siteprofile_init(args, settings)
    store = SiteProfileStore(settings.profile_dir)
    if args.action == "list":
        profiles = store.load()
        if not profiles:
            print("(no site profiles defined)")
            return 0
        for profile in sorted(profiles):
            for host in sorted(profiles[profile]):
                for logical, ref in sorted(profiles[profile][host].items()):
                    print(f"{profile} {host} {logical} -> {ref}")
        return 0
    if args.action == "set":
        if not _check_ref_name(args.ref):
            return _reject_invalid_ref(args.ref)
        store.set_mapping(args.profile, args.host, args.logical, args.ref)
        print(f"mapped {args.profile}/{args.host}: {args.logical} -> {args.ref} (names only)")
        return 0
    if args.action == "delete":
        if store.delete_mapping(args.profile, args.host, args.logical):
            print(f"deleted mapping {args.profile}/{args.host}: {args.logical}")
            return 0
        print(f"no mapping {args.profile}/{args.host}: {args.logical}", file=sys.stderr)
        return 1
    return 2


def _handle_sitecredential(args: argparse.Namespace, settings: Settings) -> int:
    store = SiteCredentialStore(settings.profile_dir)
    if args.action == "list":
        mapping = store.load()
        if not mapping:
            print("(no site credential mappings defined)")
            return 0
        for host in sorted(mapping):
            print(f"{host} -> {mapping[host]}")
        return 0
    if args.action == "set":
        if not _check_ref_name(args.ref):
            return _reject_invalid_ref(args.ref)
        store.set_mapping(args.host, args.ref)
        print(f"mapped {args.host} -> {args.ref} (names only)")
        return 0
    if args.action == "delete":
        if store.delete_mapping(args.host):
            print(f"deleted mapping {args.host}")
            return 0
        print(f"no mapping for host {args.host}", file=sys.stderr)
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
    if args.command == "siteprofile":
        return _handle_siteprofile(args, settings)
    if args.command == "sitecredential":
        return _handle_sitecredential(args, settings)
    if args.command == "artifacts":
        return _handle_artifacts(args, settings)
    if args.command == "profilebackup":
        return _handle_profilebackup(args, settings)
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
        result = _run_with_politeness(raw, settings, PolitenessTracker(settings.state_dir))
        processed.record(result)
    deliver(result, settings, outbox)
    outbox.flush(settings)
    return result


def _run_with_politeness(
    raw: dict[str, Any], settings: Settings, politeness: PolitenessTracker, **run_kwargs: Any
) -> Result:
    """B-27: enforce the configured pacing (global min job delay + per-host delay) before
    a job actually starts. The wait is logged and reported in result.details as
    politeness_waited_s. Duplicates (cached results) never consume a turn."""
    host = urlsplit(str(raw.get("url") or "")).hostname
    waited = politeness.acquire_turn(
        host,
        min_job_delay_s=settings.min_job_delay_s,
        per_host_delay_s=settings.per_host_delay_s,
    )
    if waited > 0:
        logger.info(
            "B-27 politeness: waited %.1fs before job start",
            waited,
            extra={"job_id": raw.get("job_id"), "host": host},
        )
    result = run_job(raw, settings, **run_kwargs)
    if waited > 0:
        result.details = {**(result.details or {}), "politeness_waited_s": round(waited, 3)}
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


def _worker_loop(
    worker_id: int,
    settings: Settings,
    poller: JobPoller,
    outbox: ResultOutbox,
    processed: ProcessedJobs,
    state: HealthState,
    stop: threading.Event,
    flush_lock: threading.Lock,
    politeness: PolitenessTracker | None = None,
) -> None:
    """One daemon worker: poll -> dedupe -> run -> record -> deliver -> flush (B-22).

    Each worker uses its OWN persistent browser profile subdir (worker 0 keeps the classic
    "chromium", worker i uses "chromium-w<i>") — never two browsers on one profile.
    """
    profile_subdir = "chromium" if worker_id == 0 else f"chromium-w{worker_id}"
    backoff = settings.poll_interval_s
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
            with flush_lock:
                _flush_outbox(settings, outbox, state)
            stop.wait(settings.poll_interval_s)
            continue
        cached = maybe_skip_duplicate(raw, settings.state_dir)
        if cached is not None:
            result = cached
            if result.type is None and raw.get("type"):
                result.type = str(raw["type"])  # B-67: backfill type for old cached results
            logger.info("duplicate job skipped", extra={"job_id": result.job_id})
        else:
            # B-27: pacing before the job starts (shared tracker, serialized across
            # workers — with max_concurrency > 1 the per-host delay also spans workers)
            if politeness is not None:
                result = _run_with_politeness(
                    raw, settings, politeness, profile_subdir=profile_subdir
                )
            else:
                result = run_job(raw, settings, profile_subdir=profile_subdir)
            processed.record(result)
        with state.lock:
            state.jobs_processed += 1
        outcome = deliver(result, settings, outbox)
        if outcome == "spooled":
            logger.warning("result spooled to outbox", extra={"job_id": result.job_id})
        with flush_lock:
            _flush_outbox(settings, outbox, state)
        if result.error is not None:
            logger.warning(
                "job finished with %s", result.error.taxonomy, extra=_result_log_extra(result)
            )
        else:
            logger.info("job succeeded", extra=_result_log_extra(result))


def _run_daemon(settings: Settings) -> int:
    state = HealthState()
    health = HealthServer(settings, state)
    health.start()
    poller = JobPoller(settings)
    outbox = ResultOutbox(settings.outbox_dir)
    processed = ProcessedJobs(settings.state_dir)
    stop = threading.Event()
    flush_lock = threading.Lock()  # B-22: serialize outbox flushes across workers
    politeness = PolitenessTracker(settings.state_dir)  # B-27: shared across workers

    def _handle_signal(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    workers = max(1, settings.max_concurrency)
    logger.info(
        "pagerunner started",
        extra={"version": __version__, "max_concurrency": workers},
    )
    with flush_lock:
        _flush_outbox(settings, outbox, state)
    try:
        if workers == 1:
            _worker_loop(
                0, settings, poller, outbox, processed, state, stop, flush_lock, politeness
            )
        else:
            # B-22: N worker threads; each polls independently (the claim is atomic
            # server-side / os.replace in the local orchestrator), runs the job on its
            # own browser profile, and reports the result
            threads = [
                threading.Thread(
                    target=_worker_loop,
                    args=(
                        i,
                        settings,
                        poller,
                        outbox,
                        processed,
                        state,
                        stop,
                        flush_lock,
                        politeness,
                    ),
                    name=f"pagerunner-worker-{i}",
                    daemon=True,
                )
                for i in range(workers)
            ]
            for thread in threads:
                thread.start()
            logger.info("B-22: %d worker threads started", workers)
            while not stop.wait(0.5):
                pass
            for thread in threads:
                thread.join()
    finally:
        health.stop()
    logger.info("pagerunner stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())

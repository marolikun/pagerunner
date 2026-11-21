"""Enqueue a job into a live orchestrator queue: ``POST {base}/jobs``.

Reads the ``PAGE_RUNNER_*`` lines from the runner env file (root-readable only), so no key
is ever typed into the shell, shell history, or chat:

    sudo /opt/pagerunner/.venv/bin/python /opt/pagerunner/tools/enqueue_job.py \
        --job /opt/pagerunner/examples/job_mock_success.json

The contract key is sent as ``Authorization: Bearer`` AND as ``X-PageRunner-Key``: the
Mistral Apps gateway strips ``Authorization``/``X-Api-Key`` before proxying to the module
but forwards custom ``X-*`` headers (verified 2026-11-21, see docs/orchestrator-api.md).
When ``PAGE_RUNNER_GATEWAY_API_KEY`` is set it is additionally sent as ``X-Api-Key`` for
the gateway itself. Keys are never printed — only the HTTP status and response body.

Exit codes: 0 = enqueued (2xx), 1 = server rejected (non-2xx), 2 = local error (bad job
file, missing config).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

try:
    from pagerunner.models.job import Job as _JobModel
except ImportError:
    _JobModel = None

DEFAULT_ENV_FILE = "/etc/pagerunner/env"
ENV_KEYS = (
    "PAGE_RUNNER_JOB_ENDPOINT",
    "PAGE_RUNNER_RESULT_ENDPOINT",
    "PAGE_RUNNER_API_KEY",
    "PAGE_RUNNER_GATEWAY_API_KEY",
)


def load_env_file(path: str | Path) -> dict[str, str]:
    """Parse a KEY=VALUE env file into a dict (comments and blank lines skipped).

    Values may be double- or single-quoted; surrounding quotes are stripped. Only keys in
    ENV_KEYS are kept.
    """
    values: dict[str, str] = {}
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key in ENV_KEYS:
            values[key] = value
    return values


def base_url_from_endpoint(job_endpoint: str) -> str:
    """Derive ``{base}`` from ``PAGE_RUNNER_JOB_ENDPOINT`` (= ``{base}/jobs/next``)."""
    base = job_endpoint.rstrip("/")
    suffix = "/jobs/next"
    if not base.endswith(suffix):
        raise ValueError(f"PAGE_RUNNER_JOB_ENDPOINT must end with {suffix!r}: {job_endpoint!r}")
    return base[: -len(suffix)]


def auth_headers(api_key: str, gateway_key: str | None = None) -> dict[str, str]:
    """Contract key as Bearer AND X-PageRunner-Key (gateway strips Authorization)."""
    headers = {
        "Authorization": f"Bearer {api_key}",
        "X-PageRunner-Key": api_key,
    }
    if gateway_key:
        headers["X-Api-Key"] = gateway_key
    return headers


def load_job(path: str | Path) -> dict[str, Any]:
    job = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(job, dict) or not job.get("job_id"):
        raise ValueError("job file must be a JSON object with a job_id")
    if _JobModel is not None:
        _JobModel.model_validate(job)
    return job


def enqueue(
    base_url: str, job: dict[str, Any], api_key: str, gateway_key: str | None = None
) -> tuple[int, str]:
    """POST the job to ``{base}/jobs``; return (status_code, response_body).

    The orchestrator's intake envelope is ``{"job_id", "type", "url", "payload": <job>}``
    — the full job goes into ``payload``; top-level extra fields would be dropped.
    """
    envelope = {
        "job_id": str(job["job_id"]),
        "type": str(job.get("type", "form_submit")),
        "url": str(job["url"]),
        "payload": job,
    }
    with httpx.Client(timeout=30.0) as client:
        response = client.post(
            f"{base_url.rstrip('/')}/jobs",
            headers=auth_headers(api_key, gateway_key),
            json=envelope,
        )
    return response.status_code, response.text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", required=True, help="path to a job JSON file")
    parser.add_argument(
        "--job-id",
        default=None,
        help="override job_id (use a fresh id for retries: the runner dedupes terminal "
        "results by job_id, so a re-sent job_id is skipped as already done)",
    )
    parser.add_argument(
        "--env-file",
        default=DEFAULT_ENV_FILE,
        help=f"runner env file to read keys from (default: {DEFAULT_ENV_FILE})",
    )
    parser.add_argument(
        "--base-url",
        default=None,
        help="override {base} (default: derived from PAGE_RUNNER_JOB_ENDPOINT in --env-file)",
    )
    args = parser.parse_args(argv)

    env: dict[str, str] = {}
    if os.path.exists(args.env_file):
        env = load_env_file(args.env_file)
    # Process environment as fallback (keeps keys out of argv/history for manual runs).
    for key in ENV_KEYS:
        env.setdefault(key, os.environ.get(key, ""))

    api_key = env.get("PAGE_RUNNER_API_KEY", "")
    gateway_key = env.get("PAGE_RUNNER_GATEWAY_API_KEY") or None
    if not api_key:
        print(
            f"ERROR: PAGE_RUNNER_API_KEY missing (looked in {args.env_file} and env)",
            file=sys.stderr,
        )
        return 2

    try:
        job = load_job(args.job)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: invalid job file {args.job}: {exc}", file=sys.stderr)
        return 2
    if args.job_id:
        job["job_id"] = args.job_id

    base_url = args.base_url
    if not base_url:
        try:
            base_url = base_url_from_endpoint(env.get("PAGE_RUNNER_JOB_ENDPOINT", ""))
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

    status, body = enqueue(base_url, job, api_key, gateway_key)
    print(f"POST {base_url.rstrip('/')}/jobs  job_id={job['job_id']}  ->  {status}")
    if body:
        print(body[:500])
    if status == 401:
        print(
            "hint: 401 = contract key rejected — check workspace secret orch_api_key",
            file=sys.stderr,
        )
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    sys.exit(main())

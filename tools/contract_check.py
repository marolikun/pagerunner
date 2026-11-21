"""Contract check for a live orchestrator endpoint (docs/orchestrator-api.md).

Runs the frozen-contract acceptance tests against any base URL — the local bridge,
a staging endpoint, or production:

    python tools/contract_check.py --base-url http://127.0.0.1:8090 --api-key SECRET
        [--wait-seconds 30] [--expect-empty]

Keys can also come from the environment (keeps them out of `ps` and shell history):
    PAGE_RUNNER_API_KEY=... PAGE_RUNNER_GATEWAY_API_KEY=... \
        python tools/contract_check.py --base-url https://<app>/api

Checks:
  1. wrong API key -> 401 on GET /jobs/next
  2. GET /jobs/next -> 204 when the queue is empty; a present job is served exactly once
     (immediate re-GET -> 204 or a *different* job) and validates against the job contract.
     With --expect-empty a pending job is a FAILURE — use it before switching the Pi to a
     live queue. Note: per contract the probe GET itself claims the job (GET = consumed),
     so a pending job must be re-enqueued afterwards; no result is posted for it, so the
     gate never marks a real job as done.
  3. POST /results (multipart: result JSON + screenshot PNG) -> 2xx

Exit code 0 when all checks pass. When the pagerunner package is importable, payloads are
validated with its pydantic models (= docs/contracts/*.schema.json); otherwise structurally.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from typing import Any

import httpx

try:
    from pagerunner.models.job import Job as _JobModel
    from pagerunner.models.result import Result as _ResultModel
except ImportError:
    _JobModel = None
    _ResultModel = None

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def run_checks(
    base_url: str,
    api_key: str,
    wait_seconds: float = 30.0,
    gateway_key: str | None = None,
    *,
    expect_empty: bool = False,
) -> list[str]:
    """Return failure descriptions; an empty list means the contract checks all passed.

    With ``expect_empty=True`` a pending job counts as failure and no result is posted for
    it (the gate must not consume/mark real jobs when run against a live queue).
    """
    failures: list[str] = []
    base = base_url.rstrip("/")
    headers = {
        "Authorization": f"Bearer {api_key}",
        # The Mistral Apps gateway strips Authorization before proxying to the module
        # but forwards custom X-* headers, so the contract key also travels here.
        "X-PageRunner-Key": api_key,
    }
    if gateway_key:
        headers["X-Api-Key"] = gateway_key

    def check(label: str, ok: bool, detail: str = "") -> None:
        if not ok:
            failures.append(f"{label}: {detail}")

    with httpx.Client(timeout=15.0) as client:
        response = client.get(f"{base}/jobs/next", headers={"Authorization": "Bearer wrong-key"})
        check("auth-401", response.status_code == 401, f"got {response.status_code}")

        job: dict[str, Any] | None = None
        deadline = time.monotonic() + wait_seconds
        last_status = -1
        while time.monotonic() < deadline:
            response = client.get(f"{base}/jobs/next", headers=headers)
            last_status = response.status_code
            if response.status_code == 204:
                break
            if response.status_code == 200:
                job = response.json()
                break
            time.sleep(0.5)
        if expect_empty:
            check(
                "queue-empty",
                job is None and last_status == 204,
                f"pending job {job.get('job_id') if job else last_status!r} was claimed by the "
                "probe GET — re-enqueue it; queue must be empty for the switch",
            )
        elif job is None:
            check("poll-204", last_status == 204, f"got {last_status}")
        else:
            if _JobModel is not None:
                try:
                    _JobModel.model_validate(job)
                except Exception as exc:
                    check("job-schema", False, str(exc))
            else:
                check(
                    "job-schema",
                    isinstance(job, dict) and bool(job.get("job_id")),
                    "payload is not an object with job_id",
                )
            again = client.get(f"{base}/jobs/next", headers=headers)
            if again.status_code == 200:
                second = again.json()
                same = isinstance(second, dict) and second.get("job_id") == job.get("job_id")
                check("consuming-get", not same, "same job_id served twice")
            else:
                check("consuming-get", again.status_code == 204, f"re-GET got {again.status_code}")

        result_payload: dict[str, Any] = {
            "job_id": (str(job.get("job_id")) if job and not expect_empty else "contract-check"),
            "status": "success",
            "error": None,
            "screenshot": None,
            "final_url": None,
            "started_at": "2026-11-21T00:00:00+00:00",
            "finished_at": "2026-11-21T00:00:01+00:00",
        }
        if _ResultModel is not None:
            try:
                _ResultModel.model_validate(result_payload)
            except Exception as exc:
                check("result-schema-local", False, str(exc))
        response = client.post(
            f"{base}/results",
            headers=headers,
            data={"result": json.dumps(result_payload)},
            files={"screenshot": ("evidence.png", PNG_1PX, "image/png")},
        )
        check(
            "result-2xx",
            200 <= response.status_code < 300,
            f"got {response.status_code}: {response.text[:200]}",
        )
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check a live orchestrator against the frozen contract"
    )
    parser.add_argument(
        "--base-url", required=True, help="e.g. http://127.0.0.1:8090 or https://<app>/api"
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="the PAGE_RUNNER_API_KEY value (default: env PAGE_RUNNER_API_KEY)",
    )
    parser.add_argument(
        "--gateway-key",
        default=None,
        help="PAGE_RUNNER_GATEWAY_API_KEY / X-Api-Key for Mistral Apps "
        "(default: env PAGE_RUNNER_GATEWAY_API_KEY)",
    )
    parser.add_argument("--wait-seconds", type=float, default=30.0)
    parser.add_argument(
        "--expect-empty",
        action="store_true",
        help="require an empty queue (204); a pending job fails the check instead of "
        "being marked done",
    )
    args = parser.parse_args(argv)
    api_key = (
        args.api_key if args.api_key is not None else os.environ.get("PAGE_RUNNER_API_KEY", "")
    )
    if not api_key.strip():
        parser.error(
            "no API key: pass --api-key or set env PAGE_RUNNER_API_KEY "
            "(check the shell variable, e.g. via 'echo ${#PAGE_RUNNER_API_KEY}')"
        )
    gateway_key = args.gateway_key
    if gateway_key is None:
        gateway_key = os.environ.get("PAGE_RUNNER_GATEWAY_API_KEY") or None
    failures = run_checks(
        args.base_url, api_key, args.wait_seconds, gateway_key, expect_empty=args.expect_empty
    )
    if failures:
        print("CONTRACT CHECK FAILED:")
        for failure in failures:
            print(f"  FAIL {failure}")
        return 1
    print("CONTRACT CHECK PASSED: auth-401, poll-204/consuming-get, job-schema, result-2xx")
    return 0


if __name__ == "__main__":
    sys.exit(main())

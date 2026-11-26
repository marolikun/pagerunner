from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from ..errors import JobRejected
from ..models.job import Job

_FORBIDDEN_VALUE_REFS = frozenset(
    {
        "password",
        "passwort",
        "pin",
        "tan",
        "iban",
        "cvv",
        "card_number",
        "kreditkartennummer",
    }
)
# Stage C1: always tabu, even for login jobs.
_FORBIDDEN_URL_PARTS = (
    "banking",
    "online-banking",
    "payment",
    "payments",
    "checkout",
    "bezahlen",
)
_LOOPBACK_MARKERS = ("127.0.0.1", "localhost", "[::1]")


def _is_local_host(host: str | None) -> bool:
    if host is None:
        return False
    if any(marker in host.lower() for marker in _LOOPBACK_MARKERS):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_link_local


def _host_allowed(host: str | None, allowed_hosts: list[str]) -> bool:
    if "*" in allowed_hosts:
        return True
    if host is None:
        return False
    host = host.lower()
    return any(
        host == entry or host.endswith("." + entry)
        for entry in allowed_hosts
        if entry and entry != "*"
    )


def validate_job(
    raw: dict[str, Any],
    *,
    allow_login: bool = False,
    allowed_hosts: list[str] | None = None,
) -> Job:
    """Validate a raw job payload against schema and policy.

    Stage C1 (banking/payment) is always rejected. Stage C2 (login) requires
    allow_login=True and a host matching allowed_hosts ("*" allows all hosts).
    """
    hosts = allowed_hosts if allowed_hosts is not None else ["*"]
    if not isinstance(raw, dict):
        raise JobRejected("job payload must be a JSON object")
    try:
        job = Job.model_validate(raw)
    except ValidationError as exc:
        raise JobRejected(
            "job schema validation failed",
            details={"errors": exc.errors(include_url=False, include_context=False)},
        ) from exc
    url = str(job.url)
    lowered = url.lower()
    host = urlsplit(url).hostname
    if any(part in lowered for part in _FORBIDDEN_URL_PARTS):
        raise JobRejected(
            "stage C1: banking/payment URLs are always rejected", details={"host": host}
        )
    if job.auth is not None:
        if not allow_login:
            raise JobRejected(
                "stage C2 disabled: set PAGE_RUNNER_ALLOW_LOGIN_JOBS=true to allow login jobs"
            )
        if not _host_allowed(host, hosts):
            raise JobRejected(
                "host not allowed by PAGE_RUNNER_ALLOWED_HOSTS", details={"host": host}
            )
    if url.startswith("http://") and not _is_local_host(host):
        raise JobRejected("plain http is only allowed for loopback/private hosts")
    # browse jobs (B-37): every goto step URL gets the same policy as the job URL.
    if job.type == "browse":
        for step in job.steps:
            if step.url:
                step_url = step.url
                step_host = urlsplit(step_url).hostname
                if any(part in step_url.lower() for part in _FORBIDDEN_URL_PARTS):
                    raise JobRejected(
                        "stage C1: banking/payment URLs are always rejected",
                        details={"host": step_host, "step": step.action},
                    )
                if step_url.startswith("http://") and not _is_local_host(step_host):
                    raise JobRejected(
                        "plain http is only allowed for loopback/private hosts",
                        details={"host": step_host, "step": step.action},
                    )
    value_refs = [field.value_ref for field in job.fields if field.value_ref is not None]
    value_refs += [step.value_ref for step in job.steps if step.value_ref]
    for value_ref in value_refs:
        if value_ref.lower() in _FORBIDDEN_VALUE_REFS:
            raise JobRejected(
                "credential-like value_ref is rejected; use auth.credential_ref instead",
                details={"value_ref": value_ref},
            )
    return job

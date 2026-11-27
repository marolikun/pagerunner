from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from ..errors import JobRejected, ProfileValueMissing, RefHostNotAllowed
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


def enforce_ref_host_scoping(
    job: Job,
    *,
    profile_store: Any,
    credential_store: Any = None,
    site_profiles: Any = None,
) -> None:
    """B-46: vault refs (credential_ref / value_ref) may pin `allowed_hosts` (Key-Vault-style
    domain scoping). The host of the job — or of a step's own goto URL — must match, otherwise
    the job is rejected BEFORE any browser starts. Names and hosts only; values are never
    touched here. Unknown refs are skipped (runtime raises profile_value_missing /
    credential_missing as before)."""
    job_host = urlsplit(str(job.url)).hostname

    def check(ref: str, host: str | None, kind: str, hosts: list[str] | None) -> None:
        if hosts is None or host is None:
            return
        if not _host_allowed(host, hosts):
            raise RefHostNotAllowed(
                f"{kind} '{ref}' is not allowed for host '{host}'",
                details={"ref": ref, "host": host, "kind": kind, "allowed_hosts": hosts},
            )

    def resolve_logical(logical: str, host: str | None) -> str:
        # B-30: with a site profile, the logical name maps to a vault ref for this host
        if job.profile and site_profiles is not None:
            try:
                return str(site_profiles.resolve(job.profile, host, logical))
            except ProfileValueMissing:
                pass  # unknown profile: runtime fails with profile_value_missing as before
        return logical

    # after resolve_auth_ref (B-49) the ref is set; guard for type-checkers and direct calls
    if job.auth is not None and job.auth.credential_ref and credential_store is not None:
        check(
            job.auth.credential_ref,
            job_host,
            "credential_ref",
            credential_store.allowed_hosts(job.auth.credential_ref),
        )
    for field in job.fields:
        if field.value_ref:
            ref = resolve_logical(field.value_ref, job_host)
            check(ref, job_host, "value_ref", profile_store.allowed_hosts(ref))
    # steps run in order: a goto step moves the "current host" for later value_refs
    current_host = job_host
    for step in job.steps:
        if step.action == "goto" and step.url:
            current_host = urlsplit(step.url).hostname
        if not step.value_ref:
            continue
        ref = resolve_logical(step.value_ref, current_host)
        check(ref, current_host, "value_ref", profile_store.allowed_hosts(ref))


def resolve_auth_ref(job: Job, *, site_credentials: Any) -> None:
    """B-49: an auth block without explicit credential_ref is resolved from the job URL's
    host via the site_credentials mapping (longest-suffix, then "default"). No mapping ->
    job_rejected. An explicit credential_ref always wins. Runs before B-46 host scoping,
    so the scope check applies to the resolved ref."""
    if job.auth is None or job.auth.credential_ref:
        return
    host = urlsplit(str(job.url)).hostname
    ref = site_credentials.resolve(host)
    if ref is None:
        raise JobRejected(
            "auth block needs an explicit credential_ref or a sitecredential mapping for this host",
            details={"host": host},
        )
    job.auth.credential_ref = ref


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

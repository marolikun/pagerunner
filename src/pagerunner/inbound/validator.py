from __future__ import annotations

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
_FORBIDDEN_URL_PARTS = (
    "login",
    "log-in",
    "signin",
    "sign-in",
    "anmeldung",
    "banking",
    "online-banking",
    "payment",
    "payments",
    "checkout",
    "bezahlen",
)
_LOCAL_HOST_MARKERS = ("127.0.0.1", "localhost", "[::1]")


def validate_job(raw: dict[str, Any]) -> Job:
    """Validate a raw job payload. Stage C jobs are rejected here, before any browser runs."""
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
    if any(part in lowered for part in _FORBIDDEN_URL_PARTS):
        raise JobRejected(
            "stage C: login/banking/payment URLs are rejected",
            details={"host": urlsplit(url).hostname},
        )
    if url.startswith("http://") and not any(marker in lowered for marker in _LOCAL_HOST_MARKERS):
        raise JobRejected("plain http is only allowed for localhost")
    for field in job.fields:
        if field.value_ref.lower() in _FORBIDDEN_VALUE_REFS:
            raise JobRejected(
                "stage C: credential-like value_ref is rejected",
                details={"value_ref": field.value_ref},
            )
    return job

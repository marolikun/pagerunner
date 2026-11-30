from __future__ import annotations

from typing import Any


class RunnerError(Exception):
    """Base error carrying a machine-readable taxonomy code."""

    taxonomy = "runner_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = details if details is not None else {}

    def to_dict(self, job_id: str, screenshot: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "taxonomy": self.taxonomy,
            "message": self.message,
            "job_id": job_id,
        }
        if self.details:
            payload["details"] = self.details
        if screenshot is not None:
            payload["screenshot"] = screenshot
        return payload


class JobRejected(RunnerError):
    """Inbound validation failed (schema or stage C)."""

    taxonomy = "job_rejected"


class SelectorNotFound(RunnerError):
    taxonomy = "selector_not_found"


class PageStructureChanged(RunnerError):
    taxonomy = "page_structure_changed"


class RunnerTimeout(RunnerError):
    taxonomy = "timeout"


class NetworkFailure(RunnerError):
    taxonomy = "network_error"


class CaptchaUnsolvable(RunnerError):
    taxonomy = "captcha_unsolvable"


class BotDetection(RunnerError):
    taxonomy = "bot_detection"


class StageBRequired(RunnerError):
    taxonomy = "stage_b_required"


class ProfileValueMissing(RunnerError):
    taxonomy = "profile_value_missing"


class CredentialMissing(RunnerError):
    taxonomy = "credential_missing"


class RefHostNotAllowed(RunnerError):
    """B-46: a vault ref (credential_ref/value_ref) is scoped to allowed_hosts and the
    job/step host is not among them — rejected before any browser starts."""

    taxonomy = "ref_host_not_allowed"


class LoginFailed(RunnerError):
    taxonomy = "login_failed"


class SessionBlocked(RunnerError):
    """B-56: the target device serves an "another session is active" page instead of the
    login form (single-user web UIs, e.g. manageable switches lock out all other access
    while one session is open) — reported as its own taxonomy, not as a broken selector."""

    taxonomy = "session_blocked"


class AlreadySubmitted(RunnerError):
    """B-62: `skip_if_text_visible` matched before submit — the confirmation text of a
    previous attempt is already on the page, so the form was submitted before (e.g. after
    a timeout retry). Aborting prevents duplicate submits (double signatures/mails)."""

    taxonomy = "already_submitted"

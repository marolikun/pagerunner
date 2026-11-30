from __future__ import annotations

import pytest

from pagerunner.errors import (
    AlreadySubmitted,
    BotDetection,
    CaptchaUnsolvable,
    CredentialMissing,
    JobRejected,
    LoginFailed,
    NetworkFailure,
    PageStructureChanged,
    ProfileValueMissing,
    RunnerError,
    RunnerTimeout,
    SelectorNotFound,
    SessionBlocked,
    StageBRequired,
)

CASES = [
    (JobRejected, "job_rejected"),
    (SelectorNotFound, "selector_not_found"),
    (PageStructureChanged, "page_structure_changed"),
    (RunnerTimeout, "timeout"),
    (NetworkFailure, "network_error"),
    (CaptchaUnsolvable, "captcha_unsolvable"),
    (BotDetection, "bot_detection"),
    (StageBRequired, "stage_b_required"),
    (ProfileValueMissing, "profile_value_missing"),
    (CredentialMissing, "credential_missing"),
    (LoginFailed, "login_failed"),
    (SessionBlocked, "session_blocked"),
    (AlreadySubmitted, "already_submitted"),
]


@pytest.mark.parametrize(("cls", "taxonomy"), CASES)
def test_taxonomy_and_payload(cls: type[RunnerError], taxonomy: str) -> None:
    err = cls("something went wrong")
    payload = err.to_dict("job-9", screenshot="/tmp/shot.png")
    assert payload["taxonomy"] == taxonomy
    assert payload["message"] == "something went wrong"
    assert payload["job_id"] == "job-9"
    assert payload["screenshot"] == "/tmp/shot.png"

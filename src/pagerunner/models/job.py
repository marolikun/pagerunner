from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, Field, HttpUrl, model_validator

# B-55: one name pattern for all refs (job_id, profile, credential_ref) — the CLI
# (`pagerunner credentials/profile set …`) enforces the same pattern, so a ref stored
# locally can always be referenced from a job (no dots, e.g. "192.168.0.17" is invalid).
REF_NAME_PATTERN = r"^[A-Za-z0-9_-]+$"


class FormField(BaseModel):
    selector: str = Field(min_length=1, max_length=512)
    # value_ref is required for fill/check/select/date (resolved locally, incl. site
    # profiles, B-30); radio needs no value — the selector picks the radio input (B-20).
    value_ref: str | None = Field(default=None, min_length=1, max_length=128)
    action: Literal["fill", "check", "select", "radio", "date"] = "fill"

    @model_validator(mode="after")
    def require_value_ref(self) -> Self:
        if self.action == "radio":
            if self.value_ref is not None:
                raise ValueError("radio action takes no value_ref; the selector picks the radio")
            return self
        if self.value_ref is None:
            raise ValueError(f"action {self.action!r} requires value_ref")
        return self


class CaptchaStep(BaseModel):
    selector: str = Field(min_length=1, max_length=512)
    kind: Literal["checkbox", "pow", "image"] = "checkbox"
    challenge_selector: str | None = Field(default=None, max_length=512)


class BrowseStep(BaseModel):
    """One verified navigation step of a `browse` job (B-37). Values only via refs."""

    action: Literal[
        "goto",
        "click",
        "fill",
        "check",
        "wait_for_selector",
        "wait_for_text",
        "scroll",
        "screenshot",
        "press",
        "extract",
        "post",
    ]
    selector: str | None = Field(default=None, min_length=1, max_length=512)
    value_ref: str | None = Field(default=None, min_length=1, max_length=128)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    text: str | None = Field(default=None, min_length=1, max_length=512)
    key: str | None = Field(default=None, min_length=1, max_length=32)
    timeout_s: int | None = Field(default=None, ge=1, le=3600)
    # B-59 raw request step (fallback for CGI device UIs, e.g. port_set.cgi): the runner
    # sends the request through the browser context (session cookies ride along) and
    # verifies status / optional body text. The body is a LITERAL string and must never
    # carry a value_ref — credentials belong to the auth block / session cookie, never
    # embedded in a job (jobs travel through the cloud queue).
    method: Literal["POST", "PUT", "PATCH"] = "POST"
    body: str | None = Field(default=None, max_length=65_536)
    content_type: str | None = Field(default=None, max_length=128)
    expect_status: int | None = Field(default=None, ge=100, le=599)
    expect_text: str | None = Field(default=None, max_length=512)
    # B-40 extract step: what to read back ("text" = inner_text, "html" = content/inner_html);
    # with selector set, only that subtree is read. Never carries values (no value_ref).
    what: Literal["text", "html"] | None = None
    max_chars: int | None = Field(default=None, ge=1, le=200_000)
    # B-57 (F-08): target frame for frame-capable steps — matched against the frame's
    # name, a numeric index ("0", "1", …) or a substring of the frame URL. None = main
    # frame. Needed for iframe/frameset device UIs (e.g. manageable switches) where menu,
    # content and actions live in different frames.
    frame: str | None = Field(default=None, min_length=1, max_length=256)
    # B-57: extract offset — start reading at this character (reads past the 1500-char
    # preview cap of earlier steps via the artifact file on the Pi).
    offset: int | None = Field(default=None, ge=0, le=200_000)

    # steps that may target a frame (goto/screenshot/press stay page-level)
    _FRAME_ACTIONS = frozenset(
        {"click", "check", "fill", "wait_for_selector", "wait_for_text", "scroll", "extract"}
    )

    @model_validator(mode="after")
    def require_step_fields(self) -> Self:
        required = {
            "goto": ("url",),
            "click": ("selector",),
            "check": ("selector",),
            "fill": ("selector", "value_ref"),
            "wait_for_selector": ("selector",),
            "wait_for_text": ("text",),
            "press": ("key",),
            "scroll": (),
            "screenshot": (),
            "extract": ("what",),
            "post": ("url",),
        }[self.action]
        for field in required:
            if getattr(self, field) is None:
                raise ValueError(f"step action {self.action!r} requires {field!r}")
        if self.action == "extract" and self.value_ref is not None:
            raise ValueError("extract takes no value_ref (read-only step, carries no values)")
        if self.action == "post" and self.value_ref is not None:
            raise ValueError(
                "post takes no value_ref — the body is a literal; credentials ride the "
                "session cookie via the auth block, never a job field"
            )
        if self.frame is not None and self.action not in self._FRAME_ACTIONS:
            raise ValueError(f"step action {self.action!r} does not support a frame target")
        if self.offset is not None and self.action != "extract":
            raise ValueError("offset is only valid for extract steps")
        return self


class AuthStep(BaseModel):
    """Login step (autonomy stage C2). Credentials are referenced, never embedded.

    B-49: `credential_ref` may be omitted — the runner then resolves it from the job
    URL's host via the `site_credentials.json` mapping (longest-suffix, then "default");
    an explicit ref always wins. B-46 host scoping applies to the resolved ref.
    B-52: `username_selector` is optional — password-only devices (e.g. manageable
    switches) have no username field; omit it and only the password is filled.
    B-54: `success_any_change` accepts "page changed after submit" as the success signal
    (for first logins where the post-login page is not yet known).
    B-51: `logout_url`/`logout_selector` release the device session after the job
    (single-user UIs block all other access while a session is open), `isolate_session`
    additionally drops the host's cookies from the persistent profile. The outcome is
    reported as `session_released` in the result.
    """

    credential_ref: str | None = Field(
        default=None, min_length=1, max_length=128, pattern=REF_NAME_PATTERN
    )
    username_selector: str | None = Field(default=None, min_length=1, max_length=512)
    password_selector: str = Field(min_length=1, max_length=512)
    submit_selector: str = Field(min_length=1, max_length=512)
    success_text: str | None = Field(default=None, max_length=512)
    success_url_contains: str | None = Field(default=None, max_length=512)
    success_any_change: bool = False
    logout_url: str | None = Field(default=None, min_length=1, max_length=2048)
    logout_selector: str | None = Field(default=None, min_length=1, max_length=512)
    isolate_session: bool = False
    mask_selectors: list[str] = Field(default_factory=list, max_length=20)


class Job(BaseModel):
    """Validated inbound job envelope. Values are referenced, never embedded."""

    job_id: str = Field(min_length=1, max_length=64, pattern=REF_NAME_PATTERN)
    type: Literal["form_submit", "screenshot", "browse", "monitor"] = "form_submit"
    url: HttpUrl
    # Optional site profile (B-30): name of a mapping in site_profiles.json on the Pi.
    # Resolves logical value_refs per host of this job's URL — names only, never values.
    profile: str | None = Field(default=None, max_length=64, pattern=REF_NAME_PATTERN)
    auth: AuthStep | None = None
    cookie_banner_selector: str | None = Field(default=None, max_length=512)
    # Default on: accept-all cookie banners are clicked automatically via a built-in
    # selector list when no explicit cookie_banner_selector is set (best experience on the
    # page). Set false to leave banners untouched.
    accept_cookies: bool = True
    fields: list[FormField] = Field(default_factory=list)
    # browse jobs (B-37): verified step list; the runner always captures a screenshot
    # (success and failure), so a "screenshot" step is an accepted no-op marker.
    steps: list[BrowseStep] = Field(default_factory=list, max_length=50)
    submit_selector: str | None = Field(default=None, max_length=512)
    success_text: str | None = Field(default=None, max_length=512)
    success_url_contains: str | None = Field(default=None, max_length=512)
    # B-62: third success signal, OR-combined with the two above — success when the URL or
    # the page content changed after submit (confirmation pages whose literal text is not
    # known in advance, e.g. campact.de's "Jetzt fehlt nur noch ein Klick"). All criteria
    # share ONE timeout_s deadline instead of each getting the full timeout sequentially.
    success_any_change: bool = False
    # B-62 idempotency guard: if this text is visible before submit, the form was already
    # submitted (e.g. after a retry) -> abort with taxonomy `already_submitted` instead of
    # submitting again (prevents double signatures / duplicate mails).
    skip_if_text_visible: str | None = Field(default=None, max_length=512)
    captcha: CaptchaStep | None = None
    timeout_s: int = Field(default=120, ge=10, le=3600)
    # Screenshot options (mainly for type="screenshot"): full page vs viewport-only, and
    # PNG vs JPEG (quality) to keep evidence payloads small enough to read back over chat.
    full_page: bool = True
    image_format: Literal["png", "jpeg"] = "png"
    image_quality: int = Field(default=80, ge=1, le=100)
    # B-35: clip the evidence screenshot to the first *visible* element matching this
    # selector (auto-scrolled into view) instead of viewport/full page — e.g. only a
    # confirmation area. `full_page` is ignored for element screenshots. Best-effort:
    # if the element is not visible in time, the runner falls back to the page screenshot.
    screenshot_selector: str | None = Field(default=None, min_length=1, max_length=512)
    # B-50 (Live View, Stufe L1): record a video of the whole job (webm artifact on the Pi,
    # 0600, path reported as Result.video). Off by default to not bloat the artifacts dir.
    record_video: bool = False
    # Browser viewport; smaller viewports produce much smaller screenshots.
    viewport_width: int = Field(default=1280, ge=320, le=3840)
    viewport_height: int = Field(default=800, ge=240, le=2160)
    # B-21 monitor jobs: watch the page (or a subtree) and report whether it changed
    # since the stored baseline. Baseline lives on the Pi (<state_dir>/monitor/<watch>.*),
    # never in the cloud — the result carries only hashes/counts, no page content.
    # `watch_name` is the STABLE baseline key across polls (job_id must be fresh per
    # enqueue — intake answers 409 on duplicates, and --job-file dedupes via
    # processed.json); defaults to job_id for one-shot runs.
    watch_name: str | None = Field(default=None, max_length=64, pattern=REF_NAME_PATTERN)
    watch_selector: str | None = Field(default=None, min_length=1, max_length=512)
    watch_what: Literal["text", "html"] = "text"
    watch_max_chars: int = Field(default=100_000, ge=100, le=1_000_000)
    # Force re-creating the baseline on the next run (e.g. after an intended site change).
    reset_baseline: bool = False

    @staticmethod
    def _auth_has_success_signal(auth: AuthStep) -> bool:
        # B-54: success_any_change is an alternative success signal for the auth block
        return bool(auth.success_text or auth.success_url_contains or auth.success_any_change)

    @model_validator(mode="after")
    def require_action_and_signal(self) -> Self:
        if self.type == "screenshot":
            # Navigate + screenshot only: no login, no form steps, no success signal needed.
            if self.auth is not None:
                raise ValueError("screenshot jobs do not support auth; use form_submit with auth")
            if self.fields or self.submit_selector or self.captcha is not None or self.steps:
                raise ValueError(
                    "screenshot jobs must not define fields/submit_selector/captcha/steps"
                )
            return self
        if self.type == "browse":
            # B-37: step list instead of a single form; auth block allowed (C2, gated in the
            # validator); success signals optional (each step verifies itself).
            if not self.steps:
                raise ValueError("browse jobs need at least one step")
            if self.fields or self.submit_selector or self.captcha is not None:
                raise ValueError(
                    "browse jobs must not define fields/submit_selector/captcha; use steps"
                )
            if self.auth is not None and not self._auth_has_success_signal(self.auth):
                raise ValueError(
                    "auth block must define success_text, success_url_contains "
                    "or success_any_change"
                )
            return self
        if self.type == "monitor":
            # B-21: page check -> diff/report. The watch result IS the outcome, so no
            # job-level success signal is needed; auth allowed (C2, own signal like browse).
            if self.fields or self.submit_selector or self.captcha is not None or self.steps:
                raise ValueError(
                    "monitor jobs must not define fields/submit_selector/captcha/steps"
                )
            if self.auth is not None and not self._auth_has_success_signal(self.auth):
                raise ValueError(
                    "auth block must define success_text, success_url_contains "
                    "or success_any_change"
                )
            return self
        if self.steps:
            raise ValueError(
                'form_submit jobs must not define steps — use type "browse" with a step '
                "list instead; form_submit uses fields + submit_selector"
            )
        has_form_steps = bool(self.fields) and self.submit_selector is not None
        if self.auth is None and not has_form_steps:
            raise ValueError("job needs an auth block or fields + submit_selector")
        if self.auth is not None and not self._auth_has_success_signal(self.auth):
            raise ValueError(
                "auth block needs its OWN success signal (success_text / success_url_contains / "
                "success_any_change inside the auth block) — separate from the form-level "
                "success signal of the job itself"
            )
        if not (self.success_text or self.success_url_contains or self.success_any_change):
            raise ValueError(
                "job must define success_text, success_url_contains or success_any_change"
            )
        return self

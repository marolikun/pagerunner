from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, Field, HttpUrl, model_validator


class FormField(BaseModel):
    selector: str = Field(min_length=1, max_length=512)
    value_ref: str = Field(min_length=1, max_length=128)
    action: Literal["fill", "check"] = "fill"


class CaptchaStep(BaseModel):
    selector: str = Field(min_length=1, max_length=512)
    kind: Literal["checkbox", "pow", "image"] = "checkbox"
    challenge_selector: str | None = Field(default=None, max_length=512)


class AuthStep(BaseModel):
    """Login step (autonomy stage C2). Credentials are referenced, never embedded."""

    credential_ref: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    username_selector: str = Field(min_length=1, max_length=512)
    password_selector: str = Field(min_length=1, max_length=512)
    submit_selector: str = Field(min_length=1, max_length=512)
    success_text: str | None = Field(default=None, max_length=512)
    success_url_contains: str | None = Field(default=None, max_length=512)
    mask_selectors: list[str] = Field(default_factory=list, max_length=20)


class Job(BaseModel):
    """Validated inbound job envelope. Values are referenced, never embedded."""

    job_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    type: Literal["form_submit", "screenshot"] = "form_submit"
    url: HttpUrl
    auth: AuthStep | None = None
    cookie_banner_selector: str | None = Field(default=None, max_length=512)
    # Default on: accept-all cookie banners are clicked automatically via a built-in
    # selector list when no explicit cookie_banner_selector is set (best experience on the
    # page). Set false to leave banners untouched.
    accept_cookies: bool = True
    fields: list[FormField] = Field(default_factory=list)
    submit_selector: str | None = Field(default=None, max_length=512)
    success_text: str | None = Field(default=None, max_length=512)
    success_url_contains: str | None = Field(default=None, max_length=512)
    captcha: CaptchaStep | None = None
    timeout_s: int = Field(default=120, ge=10, le=3600)
    # Screenshot options (mainly for type="screenshot"): full page vs viewport-only, and
    # PNG vs JPEG (quality) to keep evidence payloads small enough to read back over chat.
    full_page: bool = True
    image_format: Literal["png", "jpeg"] = "png"
    image_quality: int = Field(default=80, ge=1, le=100)
    # Browser viewport; smaller viewports produce much smaller screenshots.
    viewport_width: int = Field(default=1280, ge=320, le=3840)
    viewport_height: int = Field(default=800, ge=240, le=2160)

    @model_validator(mode="after")
    def require_action_and_signal(self) -> Self:
        if self.type == "screenshot":
            # Navigate + screenshot only: no login, no form steps, no success signal needed.
            if self.auth is not None:
                raise ValueError("screenshot jobs do not support auth; use form_submit with auth")
            if self.fields or self.submit_selector or self.captcha is not None:
                raise ValueError("screenshot jobs must not define fields/submit_selector/captcha")
            return self
        has_form_steps = bool(self.fields) and self.submit_selector is not None
        if self.auth is None and not has_form_steps:
            raise ValueError("job needs an auth block or fields + submit_selector")
        if self.auth is not None and not (self.auth.success_text or self.auth.success_url_contains):
            raise ValueError("auth block must define success_text or success_url_contains")
        if not self.success_text and not self.success_url_contains:
            raise ValueError("job must define success_text or success_url_contains")
        return self

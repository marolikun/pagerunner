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


class Job(BaseModel):
    """Validated inbound job envelope. Values are referenced, never embedded."""

    job_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    type: Literal["form_submit"] = "form_submit"
    url: HttpUrl
    cookie_banner_selector: str | None = Field(default=None, max_length=512)
    fields: list[FormField] = Field(min_length=1)
    submit_selector: str = Field(min_length=1, max_length=512)
    success_text: str | None = Field(default=None, max_length=512)
    success_url_contains: str | None = Field(default=None, max_length=512)
    captcha: CaptchaStep | None = None
    timeout_s: int = Field(default=120, ge=10, le=3600)

    @model_validator(mode="after")
    def require_success_signal(self) -> Self:
        if not self.success_text and not self.success_url_contains:
            raise ValueError("job must define success_text or success_url_contains")
        return self

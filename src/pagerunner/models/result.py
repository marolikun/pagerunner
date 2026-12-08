from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorPayload(BaseModel):
    taxonomy: str
    message: str
    job_id: str
    details: dict[str, Any] = Field(default_factory=dict)
    screenshot: str | None = None


class Result(BaseModel):
    job_id: str
    # B-67: job type echoed into the result so the orchestrator's list_pagerunner_jobs can
    # show it (the route reads payload["type"]). Optional: old cached results lack it.
    type: str | None = None
    status: Literal["success", "failed", "stage_b_required"]
    error: ErrorPayload | None = None
    screenshot: str | None = None
    final_url: str | None = None
    # B-50 L1: video recording of the job (webm artifact on the Pi, 0600) when the job set
    # record_video=true; None otherwise. Content is NOT posted to the cloud with the result.
    video: str | None = None
    started_at: datetime
    finished_at: datetime
    # B-40: read-back payload of browse "extract" steps (what/chars/path/preview per step);
    # full clamped text lives in the artifact file on the Pi, never in the cloud queue beyond
    # the preview. None when the job had no extract step.
    details: dict[str, Any] | None = None
    # B-51: outcome of the post-auth session release on the device ("true" = logout ran /
    # cookies dropped, "false" = configured but failed, "unknown" = nothing configured or
    # browser already dead, e.g. watchdog kill). None for jobs without an auth block.
    session_released: Literal["true", "false", "unknown"] | None = None

    @property
    def duration_s(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()

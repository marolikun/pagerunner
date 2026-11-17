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
    status: Literal["success", "failed", "stage_b_required"]
    error: ErrorPayload | None = None
    screenshot: str | None = None
    final_url: str | None = None
    started_at: datetime
    finished_at: datetime

    @property
    def duration_s(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()

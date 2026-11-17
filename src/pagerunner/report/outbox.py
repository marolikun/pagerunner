from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import httpx

from ..config import Settings
from ..errors import NetworkFailure
from ..models.result import Result
from .reporter import report_result

logger = logging.getLogger("pagerunner.outbox")


class ResultOutbox:
    """Local spool for results whose outbound report failed, so no result is lost."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def enqueue(self, result: Result) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "_", result.job_id)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        path = self.directory / f"{stamp}_{safe_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(result.model_dump_json(), encoding="utf-8")
        tmp.replace(path)
        return path

    def pending(self) -> list[Path]:
        if not self.directory.exists():
            return []
        return sorted(self.directory.glob("*.json"))

    def load(self, path: Path) -> Result:
        return Result.model_validate_json(path.read_text(encoding="utf-8"))

    def remove(self, path: Path) -> None:
        path.unlink(missing_ok=True)

    def flush(self, settings: Settings, *, client: httpx.Client | None = None) -> int:
        sent = 0
        for path in self.pending():
            result = self.load(path)
            try:
                report_result(result, settings, client=client)
            except NetworkFailure as exc:
                logger.warning("outbox flush stopped, %s still pending: %s", path.name, exc)
                break
            self.remove(path)
            sent += 1
        return sent


def deliver(
    result: Result,
    settings: Settings,
    outbox: ResultOutbox,
    *,
    client: httpx.Client | None = None,
) -> Literal["noop", "sent", "spooled"]:
    """Report a result outbound; on failure spool it in the outbox for a later retry."""
    if settings.result_endpoint is None:
        return "noop"
    try:
        report_result(result, settings, client=client)
        return "sent"
    except NetworkFailure as exc:
        outbox.enqueue(result)
        logger.warning("result report failed, spooled to outbox: %s (%s)", result.job_id, exc)
        return "spooled"

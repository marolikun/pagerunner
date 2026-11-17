from __future__ import annotations

from pathlib import Path

import httpx

from ..client import auth_headers
from ..config import Settings
from ..errors import NetworkFailure
from ..models.result import Result


def report_result(
    result: Result, settings: Settings, *, client: httpx.Client | None = None
) -> None:
    """Outbound POST of the result JSON plus the screenshot evidence (multipart)."""
    endpoint = settings.result_endpoint
    if endpoint is None:
        return
    data = {"result": result.model_dump_json()}
    files: dict[str, tuple[str, bytes, str]] | None = None
    if result.screenshot is not None:
        path = Path(result.screenshot)
        if path.is_file():
            files = {"screenshot": (path.name, path.read_bytes(), "image/png")}
    if client is not None:
        _post(client, endpoint, settings, data, files)
        return
    with httpx.Client(timeout=30.0) as owned:
        _post(owned, endpoint, settings, data, files)


def _post(
    client: httpx.Client,
    endpoint: str,
    settings: Settings,
    data: dict[str, str],
    files: dict[str, tuple[str, bytes, str]] | None,
) -> None:
    try:
        response = client.post(endpoint, headers=auth_headers(settings), data=data, files=files)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise NetworkFailure(f"result report failed: {exc}") from exc

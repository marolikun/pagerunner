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
            shot = path.read_bytes()
            # sniff magic bytes (jpeg screenshots are .jpg since the image_format option);
            # the orchestrator sniffs the same way, but the declared part type should match
            ctype = "image/jpeg" if shot.startswith(b"\xff\xd8") else "image/png"
            files = {"screenshot": (path.name, shot, ctype)}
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

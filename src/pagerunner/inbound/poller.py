from __future__ import annotations

from typing import Any

import httpx

from ..client import auth_headers
from ..config import Settings
from ..errors import NetworkFailure


class JobPoller:
    """Outbound polling of the next job from the orchestrator."""

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self._settings = settings
        self._client = client

    def poll(self) -> dict[str, Any] | None:
        if self._settings.job_endpoint is None:
            return None
        if self._client is not None:
            return self._fetch(self._client)
        with httpx.Client(timeout=15.0) as client:
            return self._fetch(client)

    def _fetch(self, client: httpx.Client) -> dict[str, Any] | None:
        endpoint = self._settings.job_endpoint
        if endpoint is None:
            return None
        try:
            response = client.get(endpoint, headers=auth_headers(self._settings))
            if response.status_code == 204:
                return None
            response.raise_for_status()
            if not response.content:
                return None
            data: Any = response.json()
        except httpx.HTTPError as exc:
            raise NetworkFailure(f"job poll failed: {exc}") from exc
        if not isinstance(data, dict):
            raise NetworkFailure("job poll returned a non-object JSON payload")
        return data

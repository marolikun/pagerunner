from __future__ import annotations

from .config import Settings


def auth_headers(settings: Settings) -> dict[str, str]:
    """Outbound auth headers for orchestrator calls.

    Two layers when the orchestrator is a Mistral App: the platform gateway authenticates
    the machine caller via ``X-Api-Key`` (a Mistral workspace API key), and the contract
    layer checks ``Authorization: Bearer $PAGE_RUNNER_API_KEY``. Local bridges ignore
    ``X-Api-Key`` and check only the Bearer key.
    """
    headers: dict[str, str] = {}
    if settings.gateway_api_key:
        headers["X-Api-Key"] = settings.gateway_api_key
    if settings.api_key:
        headers["Authorization"] = f"Bearer {settings.api_key}"
    return headers

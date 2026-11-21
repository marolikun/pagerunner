from __future__ import annotations

from .config import Settings


def auth_headers(settings: Settings) -> dict[str, str]:
    """Outbound auth headers for orchestrator calls.

    Two layers when the orchestrator is a Mistral App: the platform gateway authenticates
    the machine caller via ``X-Api-Key`` (a Mistral workspace API key), and the contract
    layer checks the contract key. Local bridges ignore ``X-Api-Key``.

    The contract key is sent twice: as ``Authorization: Bearer $PAGE_RUNNER_API_KEY`` and as
    ``X-PageRunner-Key``. The Mistral Apps gateway strips ``Authorization``/``X-Api-Key``
    before proxying to the module (verified 2026-11-21 via header dump at the module), but
    forwards custom ``X-*`` headers — so behind that gateway the key arrives via
    ``X-PageRunner-Key``. Orchestrators accept either header.
    """
    headers: dict[str, str] = {}
    if settings.gateway_api_key:
        headers["X-Api-Key"] = settings.gateway_api_key
    if settings.api_key:
        headers["Authorization"] = f"Bearer {settings.api_key}"
        headers["X-PageRunner-Key"] = settings.api_key
    return headers

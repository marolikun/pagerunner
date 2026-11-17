from __future__ import annotations

from .config import Settings


def auth_headers(settings: Settings) -> dict[str, str]:
    if settings.api_key:
        return {"Authorization": f"Bearer {settings.api_key}"}
    return {}

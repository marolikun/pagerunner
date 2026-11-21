from __future__ import annotations

from pagerunner.client import auth_headers
from pagerunner.config import Settings


def test_auth_headers_contract_key_only() -> None:
    headers = auth_headers(Settings(api_key="contract-key"))
    assert headers == {
        "Authorization": "Bearer contract-key",
        "X-PageRunner-Key": "contract-key",
    }


def test_auth_headers_adds_gateway_key_for_mistral_apps() -> None:
    headers = auth_headers(Settings(api_key="contract-key", gateway_api_key="gw-key"))
    assert headers == {
        "Authorization": "Bearer contract-key",
        "X-PageRunner-Key": "contract-key",
        "X-Api-Key": "gw-key",
    }


def test_auth_headers_empty_without_keys() -> None:
    assert auth_headers(Settings()) == {}

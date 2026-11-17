from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from pagerunner.config import Settings
from pagerunner.errors import NetworkFailure
from pagerunner.inbound.poller import JobPoller


def _settings() -> Settings:
    return Settings(
        job_endpoint="https://jobs.example.invalid/next",
        api_key="test-key",
    )


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_poll_returns_job_dict_with_auth_header() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization", "")
        return httpx.Response(200, json={"job_id": "j-1", "type": "form_submit"})

    poller = JobPoller(_settings(), client=_client(handler))
    assert poller.poll() == {"job_id": "j-1", "type": "form_submit"}
    assert seen["auth"] == "Bearer test-key"


def test_poll_204_returns_none() -> None:
    poller = JobPoller(_settings(), client=_client(lambda request: httpx.Response(204)))
    assert poller.poll() is None


def test_poll_without_endpoint_returns_none() -> None:
    assert JobPoller(Settings()).poll() is None


def test_poll_network_error_raises_network_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    poller = JobPoller(_settings(), client=_client(handler))
    with pytest.raises(NetworkFailure):
        poller.poll()


def test_poll_http_500_raises_network_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, request=request)

    poller = JobPoller(_settings(), client=_client(handler))
    with pytest.raises(NetworkFailure):
        poller.poll()


def test_poll_non_object_payload_raises() -> None:
    poller = JobPoller(_settings(), client=_client(lambda request: httpx.Response(200, json=[1])))
    with pytest.raises(NetworkFailure):
        poller.poll()

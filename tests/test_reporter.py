from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from pagerunner.config import Settings
from pagerunner.errors import NetworkFailure
from pagerunner.models.result import Result
from pagerunner.report.reporter import report_result


def _result(screenshot: str | None = None) -> Result:
    now = datetime.now(UTC)
    return Result(
        job_id="j-1", status="success", screenshot=screenshot, started_at=now, finished_at=now
    )


def test_report_posts_result_and_screenshot(tmp_path: Path) -> None:
    shot = tmp_path / "j-1.png"
    shot.write_bytes(b"\x89PNG fake")
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["content_type"] = request.headers.get("Content-Type", "")
        seen["body"] = request.content.decode("utf-8", errors="replace")
        return httpx.Response(200, request=request)

    settings = Settings(result_endpoint="https://results.example.invalid/", api_key="k")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    report_result(_result(screenshot=str(shot)), settings, client=client)
    assert seen["auth"] == "Bearer k"
    assert "multipart/form-data" in str(seen["content_type"])
    body = str(seen["body"])
    assert '"status":"success"' in body
    assert 'filename="j-1.png"' in body


def test_report_without_endpoint_is_noop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected when endpoint is unset")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    report_result(_result(), Settings(), client=client)


def test_report_http_error_raises_network_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, request=request)

    settings = Settings(result_endpoint="https://results.example.invalid/")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(NetworkFailure):
        report_result(_result(), settings, client=client)


def test_report_missing_screenshot_file_is_skipped(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert b"filename=" not in request.content
        return httpx.Response(200, request=request)

    settings = Settings(result_endpoint="https://results.example.invalid/")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    report_result(_result(screenshot=str(tmp_path / "missing.png")), settings, client=client)


def test_report_screenshot_content_type_matches_magic_bytes(tmp_path: Path) -> None:
    # B-62-era jobs can be jpeg (image_format option) — the multipart part type must match
    jpg = tmp_path / "j-1.jpg"
    jpg.write_bytes(b"\xff\xd8\xff fake-jpeg")
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = request.content
        return httpx.Response(200, request=request)

    settings = Settings(result_endpoint="https://results.example.invalid/", api_key="k")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    report_result(_result(screenshot=str(jpg)), settings, client=client)
    body = seen["body"]
    assert isinstance(body, bytes)
    assert b'filename="j-1.jpg"' in body
    assert b"Content-Type: image/jpeg" in body

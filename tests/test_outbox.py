from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import httpx

from pagerunner.config import Settings
from pagerunner.models.result import Result
from pagerunner.report.outbox import ResultOutbox, deliver


def _result(job_id: str = "j-1") -> Result:
    now = datetime.now(UTC)
    return Result(job_id=job_id, status="success", started_at=now, finished_at=now)


def test_enqueue_pending_load_remove(tmp_path: Path) -> None:
    outbox = ResultOutbox(tmp_path / "outbox")
    result = _result("job-9")
    path = outbox.enqueue(result)
    assert path.is_file()
    assert outbox.pending() == [path]
    assert outbox.load(path) == result
    outbox.remove(path)
    assert outbox.pending() == []


def test_deliver_sent_with_mock_endpoint(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.content.decode("utf-8", errors="replace"))
        return httpx.Response(200, request=request)

    settings = Settings(
        result_endpoint="https://results.example.invalid/",
        outbox_dir=tmp_path / "outbox",
    )
    outbox = ResultOutbox(settings.outbox_dir)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert deliver(_result(), settings, outbox, client=client) == "sent"
    assert outbox.pending() == []
    assert seen[0].startswith("result=")
    assert "j-1" in seen[0]


def test_deliver_spooled_then_flushed(tmp_path: Path) -> None:
    settings = Settings(
        result_endpoint="https://results.example.invalid/",
        outbox_dir=tmp_path / "outbox",
    )
    outbox = ResultOutbox(settings.outbox_dir)

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    failing_client = httpx.Client(transport=httpx.MockTransport(failing))
    assert deliver(_result("j-2"), settings, outbox, client=failing_client) == "spooled"
    assert len(outbox.pending()) == 1

    def working(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, request=request)

    working_client = httpx.Client(transport=httpx.MockTransport(working))
    assert outbox.flush(settings, client=working_client) == 1
    assert outbox.pending() == []


def test_deliver_noop_without_endpoint(tmp_path: Path) -> None:
    settings = Settings(outbox_dir=tmp_path / "outbox")
    outbox = ResultOutbox(settings.outbox_dir)
    assert deliver(_result(), settings, outbox) == "noop"
    assert outbox.pending() == []


def test_flush_stops_on_first_failure(tmp_path: Path) -> None:
    settings = Settings(
        result_endpoint="https://results.example.invalid/", outbox_dir=tmp_path / "outbox"
    )
    outbox = ResultOutbox(settings.outbox_dir)
    outbox.enqueue(_result("a"))
    outbox.enqueue(_result("b"))

    def failing(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    failing_client = httpx.Client(transport=httpx.MockTransport(failing))
    assert outbox.flush(settings, client=failing_client) == 0
    assert len(outbox.pending()) == 2

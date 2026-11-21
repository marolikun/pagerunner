from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from local_orchestrator import create_server  # noqa: E402

from pagerunner.config import Settings
from pagerunner.inbound.poller import JobPoller
from pagerunner.models.result import Result


def _job(job_id: str) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "type": "form_submit",
        "url": "http://127.0.0.1:8765/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "Danke",
    }


def _result(job_id: str) -> Result:
    now = datetime.now(UTC)
    return Result(job_id=job_id, status="success", started_at=now, finished_at=now)


def _start(tmp_path: Path, token: str = "tok") -> tuple[Any, Settings, int]:
    server = create_server("127.0.0.1", 0, tmp_path / "orch", token)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    settings = Settings(
        job_endpoint=f"http://127.0.0.1:{port}/jobs/next",
        result_endpoint=f"http://127.0.0.1:{port}/results",
        api_key=token,
    )
    return server, settings, port


def test_hot_drop_claim_and_result_roundtrip(tmp_path: Path) -> None:
    server, settings, _port = _start(tmp_path)
    base = tmp_path / "orch"
    try:
        poller = JobPoller(settings)
        assert poller.poll() is None

        (base / "incoming" / "job_lo-1.json").write_text(json.dumps(_job("lo-1")), encoding="utf-8")
        raw = poller.poll()
        assert raw is not None and raw["job_id"] == "lo-1"
        assert (base / "active" / "job_lo-1.json").is_file()
        assert poller.poll() is None

        endpoint = settings.result_endpoint
        assert endpoint is not None
        response = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {settings.api_key}"},
            data={"result": _result("lo-1").model_dump_json()},
            files={"screenshot": ("shot.png", b"\x89PNG mock", "image/png")},
            timeout=10.0,
        )
        assert response.status_code == 200
        stored = [p.name for p in (base / "results").iterdir()]
        assert any(name.endswith("_lo-1.json") for name in stored)
        assert any(name.endswith("_lo-1.png") for name in stored)
        assert not (base / "active" / "job_lo-1.json").exists()
    finally:
        server.shutdown()
        server.server_close()


def test_invalid_result_is_rejected_422(tmp_path: Path) -> None:
    server, settings, _port = _start(tmp_path)
    try:
        endpoint = settings.result_endpoint
        assert endpoint is not None
        response = httpx.post(
            endpoint,
            headers={"Authorization": f"Bearer {settings.api_key}"},
            files={"result": (None, "this is not json")},
            timeout=10.0,
        )
        assert response.status_code == 422
    finally:
        server.shutdown()
        server.server_close()


def test_wrong_token_gets_401(tmp_path: Path) -> None:
    server, settings, _port = _start(tmp_path, token="right")
    try:
        bad = Settings(
            job_endpoint=settings.job_endpoint,
            api_key="wrong",
        )
        from pagerunner.errors import NetworkFailure

        with pytest.raises(NetworkFailure):
            JobPoller(bad).poll()
    finally:
        server.shutdown()
        server.server_close()


def test_custom_header_key_accepted_without_authorization(tmp_path: Path) -> None:
    """Behind the Mistral Apps gateway, Authorization is stripped; X-PageRunner-Key must work."""
    server, settings, port = _start(tmp_path, token="tok")
    try:
        response = httpx.get(
            f"http://127.0.0.1:{port}/jobs/next",
            headers={"X-PageRunner-Key": "tok"},
            timeout=10.0,
        )
        assert response.status_code == 204
        bad = httpx.get(
            f"http://127.0.0.1:{port}/jobs/next",
            headers={"X-PageRunner-Key": "nope"},
            timeout=10.0,
        )
        assert bad.status_code == 401
    finally:
        server.shutdown()
        server.server_close()

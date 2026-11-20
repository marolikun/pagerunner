from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from mock_orchestrator import create_server  # noqa: E402

from pagerunner.config import Settings
from pagerunner.errors import NetworkFailure
from pagerunner.inbound.poller import JobPoller
from pagerunner.inbound.validator import validate_job
from pagerunner.models.result import Result
from pagerunner.report.outbox import ResultOutbox, deliver


def _demo_job() -> dict[str, Any]:
    return {
        "job_id": "contract-1",
        "type": "form_submit",
        "url": "http://127.0.0.1:8765/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "Danke",
    }


def test_orchestrator_contract_roundtrip(tmp_path: Path) -> None:
    received_dir = tmp_path / "received"
    server = create_server("127.0.0.1", 0, "test-key", [_demo_job()], received_dir)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        settings = Settings(
            job_endpoint=f"http://127.0.0.1:{port}/jobs/next",
            result_endpoint=f"http://127.0.0.1:{port}/results",
            api_key="test-key",
            outbox_dir=tmp_path / "outbox",
        )
        poller = JobPoller(settings)
        raw = poller.poll()
        assert raw is not None
        assert raw["job_id"] == "contract-1"
        job = validate_job(raw)
        assert job.job_id == "contract-1"
        assert poller.poll() is None

        shot = tmp_path / "contract-1.png"
        shot.write_bytes(b"\x89PNG mock")
        now = datetime.now(UTC)
        result = Result(
            job_id=job.job_id,
            status="success",
            screenshot=str(shot),
            started_at=now,
            finished_at=now,
        )
        outbox = ResultOutbox(settings.outbox_dir)
        assert deliver(result, settings, outbox) == "sent"
        assert outbox.pending() == []

        stored_files = sorted(p.name for p in received_dir.iterdir())
        assert any(name.endswith("_contract-1.json") for name in stored_files)
        assert any(name.endswith("_contract-1.png") for name in stored_files)
        stored = json.loads(
            next(
                p for p in received_dir.iterdir() if p.name.endswith("_contract-1.json")
            ).read_text(encoding="utf-8")
        )
        parsed = Result.model_validate(stored)
        assert parsed.status == "success"
        png = next(p for p in received_dir.iterdir() if p.name.endswith("_contract-1.png"))
        assert png.read_bytes() == b"\x89PNG mock"
    finally:
        server.shutdown()
        server.server_close()


def test_orchestrator_rejects_wrong_key(tmp_path: Path) -> None:
    server = create_server("127.0.0.1", 0, "right-key", [], tmp_path / "received")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        settings = Settings(job_endpoint=f"http://127.0.0.1:{port}/jobs/next", api_key="wrong-key")
        with pytest.raises(NetworkFailure):
            JobPoller(settings).poll()
    finally:
        server.shutdown()
        server.server_close()

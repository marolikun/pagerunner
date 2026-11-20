from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from contract_check import run_checks  # noqa: E402
from local_orchestrator import create_server  # noqa: E402


def _job(job_id: str) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "type": "form_submit",
        "url": "http://127.0.0.1:8765/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "Danke",
    }


def test_contract_check_passes_against_local_bridge(tmp_path: Path) -> None:
    base = tmp_path / "orch"
    (base / "incoming").mkdir(parents=True)
    (base / "incoming" / "job_cc-1.json").write_text(json.dumps(_job("cc-1")), encoding="utf-8")
    server = create_server("127.0.0.1", 0, base, "tok")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        failures = run_checks(f"http://127.0.0.1:{port}", "tok", wait_seconds=5.0)
        assert failures == [], failures
    finally:
        server.shutdown()
        server.server_close()


def test_contract_check_detects_wrong_key_only_server(tmp_path: Path) -> None:
    server = create_server("127.0.0.1", 0, tmp_path / "orch2", "right")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        failures = run_checks(f"http://127.0.0.1:{port}", "wrong", wait_seconds=2.0)
        assert any(f.startswith("result-2xx") for f in failures)
        assert not any(f.startswith("auth-401") for f in failures)
    finally:
        server.shutdown()
        server.server_close()

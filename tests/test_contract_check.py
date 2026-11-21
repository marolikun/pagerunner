from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from contract_check import main, run_checks  # noqa: E402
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


def test_expect_empty_fails_on_pending_job_without_consuming_it(tmp_path: Path) -> None:
    base = tmp_path / "orch3"
    (base / "incoming").mkdir(parents=True)
    (base / "incoming" / "job_pending.json").write_text(
        json.dumps(_job("pending-1")), encoding="utf-8"
    )
    server = create_server("127.0.0.1", 0, base, "tok")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}"
        failures = run_checks(url, "tok", wait_seconds=2.0, expect_empty=True)
        assert any(f.startswith("queue-empty") and "pending-1" in f for f in failures)
        # no result was posted for the real job (the synthetic one uses job_id contract-check)
        assert not any(f.startswith("result-2xx") for f in failures)
        # contract GET is consuming: the probe itself claimed the job (re-enqueue it)
        again = httpx.get(f"{url}/jobs/next", headers={"Authorization": "Bearer tok"})
        assert again.status_code == 204
    finally:
        server.shutdown()
        server.server_close()


def test_main_reads_keys_from_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path / "orch4"
    (base / "incoming").mkdir(parents=True)
    server = create_server("127.0.0.1", 0, base, "env-tok")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        monkeypatch.setenv("PAGE_RUNNER_API_KEY", "env-tok")
        monkeypatch.setenv("PAGE_RUNNER_GATEWAY_API_KEY", "")
        rc = main(["--base-url", url, "--expect-empty", "--wait-seconds", "2"])
        assert rc == 0
        monkeypatch.delenv("PAGE_RUNNER_API_KEY")
        with pytest.raises(SystemExit):
            main(["--base-url", url])
    finally:
        server.shutdown()
        server.server_close()

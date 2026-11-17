from __future__ import annotations

import json
import urllib.request

from pagerunner.config import Settings
from pagerunner.health import HealthServer, HealthState


def test_health_endpoint_serves_json_on_loopback(settings: Settings) -> None:
    state = HealthState()
    server = HealthServer(settings, state)
    server.start()
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{server.port}/health", timeout=5
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert response.status == 200
        assert payload["status"] == "ok"
        assert payload["jobs_processed"] == 0
        assert payload["outbox_pending"] == 0
        assert payload["last_poll"] is None
    finally:
        server.stop()

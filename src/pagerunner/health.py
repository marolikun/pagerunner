from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import __version__
from .config import Settings


@dataclass
class HealthState:
    last_poll: datetime | None = None
    queue_length: int = 0
    jobs_processed: int = 0
    outbox_pending: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


class HealthServer:
    """Loopback-only health endpoint. The host is validated in config.load_settings."""

    def __init__(self, settings: Settings, state: HealthState) -> None:
        self._settings = settings
        self._state = state
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("health server is not running")
        return int(self._server.server_address[1])

    def start(self) -> None:
        state = self._state

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path.rstrip("/") not in {"", "/health"}:
                    self.send_error(404)
                    return
                with state.lock:
                    payload: dict[str, Any] = {
                        "status": "ok",
                        "version": __version__,
                        "last_poll": state.last_poll.isoformat() if state.last_poll else None,
                        "queue_length": state.queue_length,
                        "jobs_processed": state.jobs_processed,
                        "outbox_pending": state.outbox_pending,
                    }
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format: str, *_args: Any) -> None:
                return

        self._server = ThreadingHTTPServer(
            (self._settings.health_host, self._settings.health_port), Handler
        )
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="pagerunner-health", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

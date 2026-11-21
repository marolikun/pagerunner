"""Local orchestrator (bridge): loopback-only job queue + result sink for PageRunner.

Implements the frozen contract (docs/orchestrator-api.md) with local-folder semantics:

- drop ``job_*.json`` files into ``<base>/incoming/`` at any time (hot drop, FIFO by mtime)
- ``GET /jobs/next`` atomically claims the oldest job into ``<base>/active/`` (visible claim)
- ``POST /results`` validates the result against the contract schema (when the pagerunner
  package is importable) and stores it as ``<base>/results/<timestamp>_<job_id>.json``
  (+ ``.png`` screenshot), then clears the matching claim

Run with the PageRunner venv python so full schema validation is available:

    /opt/pagerunner/.venv/bin/python tools/local_orchestrator.py

Env: ``LOCAL_ORCH_TOKEN`` (required, constant-time compared), ``LOCAL_ORCH_BASE``
(default ``/var/lib/local-orchestrator``). Binds to 127.0.0.1 only.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
import time
from email.parser import BytesParser
from email.policy import HTTP as HTTP_POLICY
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

try:
    from pagerunner.models.result import Result as _ResultModel
except ImportError:
    _ResultModel = None  # running with a bare system python: structural check only

logger = logging.getLogger("local-orchestrator")

DEFAULT_BASE = Path("/var/lib/local-orchestrator")


class OrchestratorState:
    def __init__(self, base: Path, token: str) -> None:
        self.base = base
        self.incoming = base / "incoming"
        self.active = base / "active"
        self.results = base / "results"
        self.token = token
        for directory in (self.incoming, self.active, self.results):
            directory.mkdir(parents=True, exist_ok=True)


def safe_name(value: str) -> str:
    return "".join(char if char.isalnum() or char in "-_" else "_" for char in value)


def claim_next_job(state: OrchestratorState) -> str | None:
    """Atomically move the oldest incoming job file to active/ and return its text."""
    files = sorted(
        (p for p in state.incoming.glob("*.json") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    for path in files:
        target = state.active / path.name
        try:
            os.replace(path, target)
            return target.read_text(encoding="utf-8")
        except OSError as exc:
            logger.warning("could not claim %s: %s", path.name, exc)
    return None


def parse_multipart(content_type: str, raw: bytes) -> tuple[str | None, bytes | None]:
    header = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode()
    msg = BytesParser(policy=HTTP_POLICY).parsebytes(header + raw)
    result_text: str | None = None
    screenshot: bytes | None = None
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        payload = part.get_payload(decode=True)
        if name == "result" and payload is not None:
            result_text = payload.decode("utf-8", "replace")
        elif name == "screenshot" and payload is not None:
            screenshot = payload
    return result_text, screenshot


def validate_result_text(text: str) -> str | None:
    """Return an error message when the result payload violates the contract, else None."""
    if _ResultModel is not None:
        try:
            _ResultModel.model_validate_json(text)
            return None
        except Exception as exc:
            return f"result does not match contract schema: {exc}"
    try:
        data: Any = json.loads(text)
    except ValueError as exc:
        return f"result is not valid JSON: {exc}"
    if not isinstance(data, dict) or not data.get("job_id") or not data.get("status"):
        return "result must be an object with job_id and status"
    return None


def make_handler(state: OrchestratorState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "LocalOrchestrator/1.0"

        def _respond(self, status: HTTPStatus, body: bytes) -> None:
            self.send_response(int(status))
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            # Accept the contract key as Bearer (direct calls) or as X-PageRunner-Key
            # (behind the Mistral Apps gateway, which strips Authorization).
            expected = f"Bearer {state.token}"
            got = self.headers.get("Authorization", "")
            custom = self.headers.get("X-PageRunner-Key", "")
            if state.token and (
                secrets.compare_digest(expected, got) or secrets.compare_digest(state.token, custom)
            ):
                return True
            self._respond(HTTPStatus.UNAUTHORIZED, b'{"error":"unauthorized"}')
            return False

        def do_GET(self) -> None:
            if self.path != "/jobs/next":
                self._respond(HTTPStatus.NOT_FOUND, b'{"error":"not found"}')
                return
            if not self._authorized():
                return
            job_text = claim_next_job(state)
            if job_text is None:
                self._respond(HTTPStatus.NO_CONTENT, b"")
            else:
                self._respond(HTTPStatus.OK, job_text.encode("utf-8"))

        def do_POST(self) -> None:
            if self.path != "/results":
                self._respond(HTTPStatus.NOT_FOUND, b'{"error":"not found"}')
                return
            if not self._authorized():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._respond(HTTPStatus.BAD_REQUEST, b'{"error":"bad content-length"}')
                return
            content_type = self.headers.get("Content-Type", "")
            raw = self.rfile.read(length) if length else b""
            if "multipart/form-data" not in content_type:
                self._respond(HTTPStatus.BAD_REQUEST, b'{"error":"expected multipart/form-data"}')
                return
            result_text, screenshot = parse_multipart(content_type, raw)
            if result_text is None:
                self._respond(HTTPStatus.BAD_REQUEST, b'{"error":"field result missing"}')
                return
            error = validate_result_text(result_text)
            if error is not None:
                self._respond(
                    HTTPStatus.UNPROCESSABLE_ENTITY, json.dumps({"error": error}).encode()
                )
                return
            job_id = str(json.loads(result_text).get("job_id", "unknown"))
            stamp = time.strftime("%Y%m%dT%H%M%S")
            base_name = f"{stamp}_{safe_name(job_id)}"
            (state.results / f"{base_name}.json").write_text(result_text, encoding="utf-8")
            if screenshot:
                (state.results / f"{base_name}.png").write_bytes(screenshot)
            for claim in state.active.glob("*.json"):
                try:
                    if json.loads(claim.read_text(encoding="utf-8")).get("job_id") == job_id:
                        claim.unlink(missing_ok=True)
                except (OSError, ValueError):
                    pass
            logger.info(
                "result stored: job_id=%s screenshot=%s", job_id, "yes" if screenshot else "no"
            )
            self._respond(HTTPStatus.OK, b'{"status":"stored"}')

        def log_message(self, fmt: str, *args: Any) -> None:
            logger.info("%s %s", self.address_string(), fmt % args)

    return Handler


def create_server(host: str, port: int, base: Path, token: str) -> ThreadingHTTPServer:
    state = OrchestratorState(base, token)
    server = ThreadingHTTPServer((host, port), make_handler(state))
    server.state = state  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Local orchestrator bridge for PageRunner "
            "(loopback only, see docs/orchestrator-api.md)"
        )
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument(
        "--base", type=Path, default=Path(os.environ.get("LOCAL_ORCH_BASE", str(DEFAULT_BASE)))
    )
    parser.add_argument(
        "--allow-remote", action="store_true", help="permit binding a non-loopback host"
    )
    args = parser.parse_args(argv)
    if args.host not in {"127.0.0.1", "localhost", "::1"} and not args.allow_remote:
        parser.error("refusing to bind a non-loopback host without --allow-remote")
    token = os.environ.get("LOCAL_ORCH_TOKEN", "")
    if not token:
        logger.error("LOCAL_ORCH_TOKEN missing - refusing to start")
        return 1
    logging.basicConfig(
        level=logging.INFO,
        format='{"ts":"%(asctime)s","level":"%(levelname)s","logger":"local-orchestrator","msg":"%(message)s"}',
    )
    server = create_server(args.host, args.port, args.base, token)
    logger.info("listening on http://%s:%d, base=%s", args.host, args.port, args.base)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

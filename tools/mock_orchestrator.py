"""Reference mock of the Mistral-side orchestrator queue (contract: docs/orchestrator-api.md).

Use it to test the Pi end-to-end locally or in CI without the real cloud:

    python tools/mock_orchestrator.py --port 9000 --api-key dev-key \
        --jobs-dir examples --received-dir /tmp/received

Then point the runner at it:

    PAGE_RUNNER_JOB_ENDPOINT=http://127.0.0.1:9000/jobs/next
    PAGE_RUNNER_RESULT_ENDPOINT=http://127.0.0.1:9000/results
    PAGE_RUNNER_API_KEY=dev-key
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pagerunner.models.result import Result

logger = logging.getLogger("mock_orchestrator")


class OrchestratorState:
    def __init__(self, api_key: str, jobs: list[dict[str, Any]], received_dir: Path) -> None:
        self.api_key = api_key
        self.jobs = list(jobs)
        self.received_dir = received_dir
        self.lock = threading.Lock()


def _authorized(handler: BaseHTTPRequestHandler, state: OrchestratorState) -> bool:
    bearer = handler.headers.get("Authorization", "")
    custom = handler.headers.get("X-PageRunner-Key", "")
    # Bearer for direct calls; X-PageRunner-Key behind the Mistral Apps gateway
    # (it strips Authorization before proxying to the module).
    return bearer == f"Bearer {state.api_key}" or custom == state.api_key


def make_handler(state: OrchestratorState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes = b"") -> None:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path != "/jobs/next":
                self._send(404, b'{"error":"not found"}')
                return
            if not _authorized(self, state):
                self._send(401, b'{"error":"unauthorized"}')
                return
            with state.lock:
                job = state.jobs.pop(0) if state.jobs else None
            if job is None:
                self._send(204)
            else:
                logger.info("serving job %s", job.get("job_id"))
                self._send(200, json.dumps(job).encode())

        def do_POST(self) -> None:
            if self.path != "/results":
                self._send(404, b'{"error":"not found"}')
                return
            if not _authorized(self, state):
                self._send(401, b'{"error":"unauthorized"}')
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            ctype = self.headers.get("Content-Type", "")
            msg = BytesParser(policy=email_policy).parsebytes(
                f"Content-Type: {ctype}\r\n\r\n".encode() + body
            )
            result_raw: str | None = None
            screenshot: tuple[str, bytes] | None = None
            for part in msg.iter_parts():
                name = part.get_param("name", header="content-disposition")
                payload = part.get_payload(decode=True) or b""
                if name == "result":
                    result_raw = payload.decode("utf-8")
                elif name == "screenshot":
                    filename = part.get_filename() or "screenshot.png"
                    screenshot = (filename, payload)
            if result_raw is None:
                self._send(422, b'{"error":"missing result field"}')
                return
            try:
                result = Result.model_validate_json(result_raw)
            except Exception as exc:
                self._send(422, json.dumps({"error": f"invalid result payload: {exc}"}).encode())
                return
            state.received_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%dT%H%M%S")
            base_name = f"{stamp}_{result.job_id}"
            (state.received_dir / f"{base_name}.json").write_text(
                result.model_dump_json(indent=2), encoding="utf-8"
            )
            if screenshot is not None:
                (state.received_dir / f"{base_name}.png").write_bytes(screenshot[1])
            logger.info("received result for job %s (status=%s)", result.job_id, result.status)
            self._send(201, json.dumps({"ack": result.job_id}).encode())

        def log_message(self, *args: Any) -> None:
            pass

    return Handler


def create_server(
    host: str, port: int, api_key: str, jobs: list[dict[str, Any]], received_dir: Path
) -> ThreadingHTTPServer:
    state = OrchestratorState(api_key, jobs, received_dir)
    server = ThreadingHTTPServer((host, port), make_handler(state))
    server.state = state  # type: ignore[attr-defined]
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mock orchestrator (see docs/orchestrator-api.md)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--api-key", default="dev-key")
    parser.add_argument(
        "--jobs-dir", type=Path, default=None, help="directory with job_*.json files, served FIFO"
    )
    parser.add_argument("--received-dir", type=Path, default=Path("received"))
    args = parser.parse_args(argv)
    jobs: list[dict[str, Any]] = []
    if args.jobs_dir is not None:
        for path in sorted(args.jobs_dir.glob("job_*.json")):
            jobs.append(json.loads(path.read_text(encoding="utf-8")))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    server = create_server(args.host, args.port, args.api_key, jobs, args.received_dir)
    logger.info(
        "mock orchestrator on http://%s:%d (jobs=%d, received_dir=%s)",
        args.host,
        args.port,
        len(jobs),
        args.received_dir,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

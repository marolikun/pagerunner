from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from enqueue_job import (  # noqa: E402
    auth_headers,
    base_url_from_endpoint,
    enqueue,
    load_env_file,
    main,
)

SECRET = "test-secret-key-0123456789abcdef"
GATEWAY = "test-gateway-key"


class _Recorder:
    def __init__(self, status: int = 201) -> None:
        self.status = status
        self.requests: list[dict[str, Any]] = []

    def make_server(self) -> HTTPServer:
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def _send(self, body: bytes) -> None:
                self.send_response(recorder.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                recorder.requests.append(
                    {
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": raw,
                    }
                )
                self._send(json.dumps({"job_id": json.loads(raw).get("job_id")}).encode())

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server


def _job(job_id: str) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "type": "form_submit",
        "url": "http://127.0.0.1:8765/index.html",
        "fields": [{"selector": "#name", "value_ref": "name"}],
        "submit_selector": "#submit",
        "success_text": "Danke",
    }


def _job_file(tmp_path: Path, job_id: str = "smoke-1") -> Path:
    path = tmp_path / "job.json"
    path.write_text(json.dumps(_job(job_id)), encoding="utf-8")
    return path


def _env_file(tmp_path: Path, base: str) -> Path:
    path = tmp_path / "env"
    path.write_text(
        "\n".join(
            [
                "# comment line",
                f"PAGE_RUNNER_JOB_ENDPOINT={base}/jobs/next",
                f"PAGE_RUNNER_RESULT_ENDPOINT={base}/results",
                f'PAGE_RUNNER_API_KEY="{SECRET}"',
                f"PAGE_RUNNER_GATEWAY_API_KEY={GATEWAY}",
                "UNRELATED_KEY=ignore-me",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return path


def test_load_env_file_parses_strips_quotes_keeps_only_known_keys(tmp_path: Path) -> None:
    values = load_env_file(_env_file(tmp_path, "http://x"))
    assert values == {
        "PAGE_RUNNER_JOB_ENDPOINT": "http://x/jobs/next",
        "PAGE_RUNNER_RESULT_ENDPOINT": "http://x/results",
        "PAGE_RUNNER_API_KEY": SECRET,
        "PAGE_RUNNER_GATEWAY_API_KEY": GATEWAY,
    }


def test_base_url_from_endpoint() -> None:
    assert base_url_from_endpoint("https://app.example/api/jobs/next") == "https://app.example/api"
    assert base_url_from_endpoint("https://app.example/api/jobs/next/") == "https://app.example/api"
    try:
        base_url_from_endpoint("https://app.example/api")
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_auth_headers_dual_key_plus_gateway() -> None:
    headers = auth_headers(SECRET, GATEWAY)
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert headers["X-PageRunner-Key"] == SECRET
    assert headers["X-Api-Key"] == GATEWAY
    assert "X-Api-Key" not in auth_headers(SECRET, None)


def test_enqueue_posts_to_base_jobs_with_all_headers(tmp_path: Path) -> None:
    recorder = _Recorder()
    server = recorder.make_server()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        status, body = enqueue(base, _job("enq-1"), SECRET, GATEWAY)
        assert status == 201
        assert json.loads(body)["job_id"] == "enq-1"
        (request,) = recorder.requests
        assert request["path"] == "/jobs"
        assert request["headers"]["authorization"] == f"Bearer {SECRET}"
        assert request["headers"]["x-pagerunner-key"] == SECRET
        assert request["headers"]["x-api-key"] == GATEWAY
        # intake envelope: full job inside "payload", not spread over the top level
        body = json.loads(request["body"])
        assert body["job_id"] == "enq-1"
        assert body["type"] == "form_submit"
        assert body["url"] == "http://127.0.0.1:8765/index.html"
        assert body["payload"]["job_id"] == "enq-1"
        assert body["payload"]["fields"] == [{"selector": "#name", "value_ref": "name"}]
    finally:
        server.shutdown()
        server.server_close()


def test_main_reads_env_file_never_prints_key(tmp_path: Path, capsys: Any) -> None:
    recorder = _Recorder()
    server = recorder.make_server()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        env_file = _env_file(tmp_path, base)
        code = main(["--job", str(_job_file(tmp_path)), "--env-file", str(env_file)])
        assert code == 0
        out = capsys.readouterr()
        assert "201" in out.out
        assert SECRET not in out.out and SECRET not in out.err
        assert GATEWAY not in out.out and GATEWAY not in out.err
        assert recorder.requests[0]["headers"]["x-pagerunner-key"] == SECRET
    finally:
        server.shutdown()
        server.server_close()


def test_main_returns_1_on_401_and_never_prints_key(tmp_path: Path, capsys: Any) -> None:
    recorder = _Recorder(status=401)
    server = recorder.make_server()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        env_file = _env_file(tmp_path, base)
        code = main(["--job", str(_job_file(tmp_path)), "--env-file", str(env_file)])
        assert code == 1
        out = capsys.readouterr()
        assert "401" in out.out
        assert SECRET not in out.out and SECRET not in out.err
    finally:
        server.shutdown()
        server.server_close()


def test_main_missing_key_returns_2(tmp_path: Path, capsys: Any) -> None:
    env_file = tmp_path / "env"
    env_file.write_text("PAGE_RUNNER_JOB_ENDPOINT=http://x/jobs/next\n", encoding="utf-8")
    code = main(["--job", str(_job_file(tmp_path)), "--env-file", str(env_file)])
    assert code == 2
    assert "PAGE_RUNNER_API_KEY missing" in capsys.readouterr().err


def test_main_invalid_job_file_returns_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"no_job_id": true}', encoding="utf-8")
    env_file = _env_file(tmp_path, "http://x")
    assert main(["--job", str(bad), "--env-file", str(env_file)]) == 2


def test_main_job_id_override_lands_in_payload(tmp_path: Path) -> None:
    recorder = _Recorder()
    server = recorder.make_server()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        env_file = _env_file(tmp_path, base)
        code = main(
            [
                "--job",
                str(_job_file(tmp_path, job_id="old-id")),
                "--job-id",
                "retry-0002",
                "--env-file",
                str(env_file),
            ]
        )
        assert code == 0
        body = json.loads(recorder.requests[0]["body"])
        assert body["job_id"] == "retry-0002"
        assert body["payload"]["job_id"] == "retry-0002"
    finally:
        server.shutdown()
        server.server_close()

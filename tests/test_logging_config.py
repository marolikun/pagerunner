from __future__ import annotations

import json
import logging

from pagerunner.logging_config import JsonFormatter, configure_logging


def test_json_formatter_emits_structured_line_with_job_id() -> None:
    record = logging.LogRecord(
        name="pagerunner",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="job %s done",
        args=("j-1",),
        exc_info=None,
    )
    record.job_id = "j-1"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["level"] == "INFO"
    assert payload["message"] == "job j-1 done"
    assert payload["job_id"] == "j-1"


def test_json_formatter_merges_all_extra_fields() -> None:
    # PR #35 logs status/final_url/screenshot/error via extra=... — they must reach the
    # journal, not only job_id (regression: formatter used to whitelist job_id only)
    record = logging.LogRecord(
        name="pagerunner",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="job succeeded",
        args=None,
        exc_info=None,
    )
    record.job_id = "screenshot-rp-0010"
    record.status = "success"
    record.final_url = "https://rp-online.de/"
    record.screenshot = "/var/lib/pagerunner/artifacts/screenshot-rp-0010.jpg"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["job_id"] == "screenshot-rp-0010"
    assert payload["status"] == "success"
    assert payload["final_url"] == "https://rp-online.de/"
    assert payload["screenshot"] == "/var/lib/pagerunner/artifacts/screenshot-rp-0010.jpg"
    # standard LogRecord attributes must not leak into the payload
    assert "pathname" not in payload and "thread" not in payload


def test_configure_logging_installs_single_json_handler() -> None:
    configure_logging()
    root = logging.getLogger()
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0].formatter, JsonFormatter)

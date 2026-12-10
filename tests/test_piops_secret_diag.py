"""Tests for tools/piops_secret_diag.py (P-24 401 diagnosis).

The tool must never print secret values — only names, lengths and SHA256
prefixes — so these tests assert that raw values stay out of the output.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import piops_secret_diag as diag  # noqa: E402


def test_sha16_prefix_length() -> None:
    assert len(diag.sha16("abc")) == 16
    assert diag.sha16("abc") == diag.sha16("abc")
    assert diag.sha16("abc") != diag.sha16("abd")


def test_classify_verdicts() -> None:
    assert diag.classify(None, "x") == "SECRET FEHLT"
    assert diag.classify((diag.sha16("k"), 1), diag.sha16("k")) == "MATCH"
    assert diag.classify((diag.sha16("other"), 5), diag.sha16("k")) == "MISMATCH"


def test_read_pi_key_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "stdin", io.StringIO("PIOPS_API_KEY=from-stdin\n"))
    assert diag.read_pi_key("-") == "from-stdin"


def test_read_pi_key_file(tmp_path: Path) -> None:
    env = tmp_path / "env"
    env.write_text("OTHER=1\nPIOPS_API_KEY=pi-value\n")
    assert diag.read_pi_key(str(env)) == "pi-value"
    assert diag.read_pi_key(str(tmp_path / "missing")) == ""


def _fake_api(monkeypatch: pytest.MonkeyPatch, values_response: dict[str, Any]) -> None:
    monkeypatch.setattr(diag, "resolve_api_key", lambda: "api-key-123")

    def fake_request(api_key: str, method: str, path: str, payload: Any = None) -> Any:
        if path == "/v1/users/me":
            return {"workspaces": [{"id": "860ea90f", "name": "Default Workspace"}]}
        if path == "/v1/secrets":
            return {"items": [{"name": "secret:workspace:piops_api_key"}]}
        if path.startswith("/v1/secrets/values"):
            return values_response
        raise AssertionError(f"unexpected call {method} {path}")

    monkeypatch.setattr(diag, "api_request", fake_request)


def test_main_match_never_prints_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pi_env = tmp_path / "env"
    pi_env.write_text("PIOPS_API_KEY=supersecret-pi-value\n")
    _fake_api(
        monkeypatch,
        {"items": [{"name": diag.PIPOPS_REF, "value": "supersecret-pi-value"}]},
    )
    rc = diag.main(["--pi-env", str(pi_env)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "VERDICT: MATCH" in out
    assert "supersecret-pi-value" not in out
    assert "api-key-123" not in out


def test_main_missing_secret_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pi_env = tmp_path / "env"
    pi_env.write_text("PIOPS_API_KEY=pi-value-xyz\n")
    _fake_api(monkeypatch, {"items": []})
    rc = diag.main(["--pi-env", str(pi_env)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "VERDICT: SECRET FEHLT" in out
    assert "pi-value-xyz" not in out


def test_main_mismatch_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pi_env = tmp_path / "env"
    pi_env.write_text("PIOPS_API_KEY=pi-value-xyz\n")
    _fake_api(
        monkeypatch,
        {"items": [{"name": diag.PIPOPS_REF, "value": "a-different-workspace-value"}]},
    )
    rc = diag.main(["--pi-env", str(pi_env)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "VERDICT: MISMATCH" in out
    assert "pi-value-xyz" not in out
    assert "a-different-workspace-value" not in out


def test_main_fix_posts_pi_key_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pi_env = tmp_path / "env"
    pi_env.write_text("PIOPS_API_KEY=pi-value-xyz\n")
    posted: dict[str, Any] = {}
    monkeypatch.setattr(diag, "resolve_api_key", lambda: "api-key-123")

    def fake_request(api_key: str, method: str, path: str, payload: Any = None) -> Any:
        if method == "POST":
            posted.update(payload or {})
            return {}
        if path == "/v1/users/me":
            return {"workspaces": []}
        if path == "/v1/secrets":
            return {"items": []}
        return {"items": []}

    monkeypatch.setattr(diag, "api_request", fake_request)
    rc = diag.main(["--pi-env", str(pi_env), "--fix"])
    out = capsys.readouterr().out
    assert rc == 0
    assert posted.get("name") == diag.PIPOPS_REF
    assert posted.get("value") == "pi-value-xyz"
    assert "UPSERT via API ok" in out
    assert "pi-value-xyz" not in out  # value only in the POST payload, never printed

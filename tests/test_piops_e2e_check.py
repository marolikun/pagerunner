"""Tests for tools/piops-e2e-check.sh (P-24 end-to-end check on the Pi).

The script must never print the Pi key: the key may only appear inside curl
headers and must be unset afterwards.
"""

from __future__ import annotations

import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "piops-e2e-check.sh"


def _content() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_script_exists_with_shebang() -> None:
    content = _content()
    assert content.startswith("#!/usr/bin/env bash")
    assert "set -u" in content


def test_smoke_expects_204_401_401() -> None:
    content = _content()
    assert "204401401" in content
    assert "X-PiOps-Key" in content
    assert "/api/piops/jobs/next" in content


def test_key_never_printed_and_unset() -> None:
    content = _content()
    assert "unset KEY" in content
    # no echo/print/printf of the key variable
    assert not re.search(r"(echo|printf|print)[^\n]*\$\{?KEY\}?", content)
    # key only used inside curl -H headers
    for line in content.splitlines():
        if "KEY" in line and "curl" not in line and "unset" not in line and "${#KEY}" not in line:
            assert "grep" in line or "cut" in line, line


def test_crosscheck_path_overridable() -> None:
    content = _content()
    assert "PIOPS_CROSSCHECK" in content
    assert "CROSSCHECK PASSED" in content


def test_diag_is_invoked_hash_only() -> None:
    content = _content()
    assert "piops_secret_diag.py" in content
    assert "--pi-env -" in content

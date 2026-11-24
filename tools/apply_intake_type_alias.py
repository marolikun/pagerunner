"""Idempotent in-place patcher for the orchestrator's intake route (job type aliases).

Equivalent to ``tools/patches/orchestrator-intake-type-alias.patch``, but robust against
context drift: the deployed ``intake/jobs.py`` may differ slightly from the patch context
(the intake patch was refined after the Pi first applied it). This script does exact string
replacement with clear errors instead of a diff.

Usage on the Pi (single command, no heredoc):

    cd ~/pagerunner-orchestrator
    python3 /opt/pagerunner/tools/apply_intake_type_alias.py

Then commit + push + redeploy the api module (see docs/runbook.md / PR #47).
"""

from __future__ import annotations

import sys
from pathlib import Path

ALIAS_BLOCK = """
# Natural-language type aliases from chat/agents (the runner validator only accepts the
# canonical literals "form_submit"/"screenshot"): normalize before enqueue.
_TYPE_ALIASES = {
    "form": "form_submit",
    "formular": "form_submit",
    "formularausfuellen": "form_submit",
    "shot": "screenshot",
}
"""

ANCHOR = "\nclass IntakeJobRequest(BaseModel):"

OLD_BLOCK = (
    "    payload = dict(body.payload)\n"
    '    payload.setdefault("job_id", body.job_id)\n'
    '    payload.setdefault("type", body.type)\n'
    '    payload.setdefault("url", body.url)\n'
)

NEW_BLOCK = (
    "    payload = dict(body.payload)\n"
    "    envelope_type = _TYPE_ALIASES.get(body.type.strip().lower(), body.type)\n"
    '    payload.setdefault("job_id", body.job_id)\n'
    '    payload.setdefault("type", envelope_type)\n'
    '    payload["type"] = _TYPE_ALIASES.get(\n'
    '        str(payload["type"]).strip().lower(), payload["type"]\n'
    "    )\n"
    '    payload.setdefault("url", body.url)\n'
)

TARGET = "apps/api/src/api/routers/api/intake/jobs.py"


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path.cwd()
    path = root / TARGET
    if not path.is_file():
        print(f"ERROR: {path} not found — run from the orchestrator clone root", file=sys.stderr)
        return 1
    src = path.read_text(encoding="utf-8")
    if "_TYPE_ALIASES" in src:
        print(f"already patched: {path}")
        return 0
    if ANCHOR not in src:
        print(f"ERROR: anchor 'class IntakeJobRequest' not found in {path}", file=sys.stderr)
        return 1
    if OLD_BLOCK not in src:
        print(f"ERROR: setdefault block not found in {path}", file=sys.stderr)
        return 1
    src = src.replace(ANCHOR, ALIAS_BLOCK + ANCHOR, 1)
    src = src.replace(OLD_BLOCK, NEW_BLOCK, 1)
    compile(src, str(path), "exec")  # syntax check before writing
    path.write_text(src, encoding="utf-8")
    print(f"patched OK: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

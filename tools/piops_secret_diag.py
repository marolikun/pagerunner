"""Diagnose P-24 401s on the deployed orchestrator's /api/piops/* routes.

The deployed app resolves its PiOps contract key ``piops_api_key`` from the
Mistral workspace secret ``secret:workspace:piops_api_key`` (platform lowercases
names) when the workload starts. When the routes answer 401 for every key,
either the workspace secret is missing, its value differs from the Pi's
``PIOPS_API_KEY`` in ``/etc/piops/env``, or the module never (re)read it.

This tool compares both sides WITHOUT printing any value — only SHA256
prefixes, lengths and names:

    sudo -v                 # once, for reading /etc/piops/env via pipe
    sudo grep '^PIOPS_API_KEY=' /etc/piops/env | python3 tools/piops_secret_diag.py --pi-env -
    python3 tools/piops_secret_diag.py --fix     # best-effort upsert of the secret via API

MISTRAL_API_KEY (a workspace API key with secrets read access) is resolved from
the environment or the mistral CLI config (~/.mistral, ~/.config/mistral) —
never pass it as argv. The VERDICT line tells which case applies:

  SECRET FEHLT  -> create `piops_api_key` in the workspace's Secrets Manager
  MISMATCH      -> set the workspace secret value to the Pi key
  MATCH         -> app-side: bind PIOPS_API_KEY=secret:workspace:piops_api_key in the
                   module `api` Secrets tab, ensure MISTRAL_SECRETS_ENABLED=true,
                   then redeploy (module restart)
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

API_BASE = "https://api.mistral.ai"
PIPOPS_REF = "secret:workspace:piops_api_key"
ORCH_REF = "secret:workspace:orch_api_key"


def sha16(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _find_key(obj: Any) -> str | None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("apiKey", "api_key") and isinstance(v, str) and v:
                return v
            found = _find_key(v)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key(item)
            if found:
                return found
    return None


def resolve_api_key() -> str | None:
    """MISTRAL_API_KEY from env, else the mistral CLI config JSON (apiKey field)."""
    key = os.environ.get("MISTRAL_API_KEY", "")
    if key:
        return key
    home = os.path.expanduser("~")
    for pattern in (f"{home}/.mistral/**/*.json", f"{home}/.config/mistral/**/*.json"):
        for path in glob.glob(pattern, recursive=True):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            found = _find_key(data)
            if found:
                return found
    return None


def api_request(api_key: str, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        API_BASE + path,
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method=method,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def read_pi_key(pi_env: str) -> str:
    """Read PIOPS_API_KEY from the Pi env file; '-' reads a PIOPS_API_KEY=... line from stdin."""
    if pi_env == "-":
        line = sys.stdin.readline().strip()
        return line.split("=", 1)[1] if "=" in line else ""
    try:
        with open(pi_env, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("PIOPS_API_KEY="):
                    return line.strip().split("=", 1)[1]
    except OSError:
        pass
    return ""


def classify(found: tuple[str, int] | None, pi_hash: str) -> str:
    if found is None:
        return "SECRET FEHLT"
    if found[0] == pi_hash:
        return "MATCH"
    return "MISMATCH"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--fix", action="store_true", help="best-effort upsert of the secret via API")
    ap.add_argument(
        "--pi-env",
        default="/etc/piops/env",
        help="Pi env file, or '-' to read a PIOPS_API_KEY=... line from stdin",
    )
    args = ap.parse_args(argv)

    api_key = resolve_api_key()
    if not api_key:
        print(
            "MISTRAL_API_KEY nicht gefunden (env oder ~/.mistral) "
            "-> export oder 'mistral login --api-key -'"
        )
        return 2
    print("MISTRAL_API_KEY ok, len", len(api_key))

    try:
        me = api_request(api_key, "GET", "/v1/users/me")
        workspaces = me.get("workspaces") or ([me["workspace"]] if me.get("workspace") else [])
        print("workspaces des Keys:", [(w.get("id"), w.get("name")) for w in workspaces])
    except (urllib.error.URLError, ValueError, KeyError) as exc:
        print("users/me fehlgeschlagen:", exc)

    try:
        listing = api_request(api_key, "GET", "/v1/secrets")
        items = listing.get("items", []) if isinstance(listing, dict) else listing
        print("secret names:", sorted(str(i.get("name")) for i in (items or []))[:60])
    except (urllib.error.URLError, ValueError):
        print("list /v1/secrets nicht verfuegbar (nur Info)")

    found: dict[str, tuple[str, int] | None] = {}
    try:
        data = api_request(api_key, "GET", f"/v1/secrets/values?names={PIPOPS_REF},{ORCH_REF}")
        items = data.get("items", []) if isinstance(data, dict) else data
        for item in items or []:
            name = str(item.get("name", "")).lower()
            value = item.get("value")
            found[name] = (sha16(value), len(value)) if isinstance(value, str) and value else None
    except urllib.error.HTTPError as exc:
        print("secrets/values HTTP", exc.code)
        return 3
    for name in (PIPOPS_REF, ORCH_REF):
        print(name, "->", found.get(name, "NOT FOUND"))

    pi_key = read_pi_key(args.pi_env)
    if not pi_key:
        print(
            "PIOPS_API_KEY nicht lesbar -> --pi-env setzen oder: "
            "sudo grep '^PIOPS_API_KEY=' /etc/piops/env | ... --pi-env -"
        )
        return 4
    pi_hash = sha16(pi_key)
    print("pi key: sha256[:16]", pi_hash, "len", len(pi_key))

    verdict = classify(found.get(PIPOPS_REF), pi_hash)
    print("VERDICT:", verdict)
    if verdict == "SECRET FEHLT":
        print(
            "  fix: Studio -> Workspace (Ziel-ID siehe 'workspaces des Keys', "
            "App liegt in 860ea90f)"
        )
        print("       -> Secrets Manager -> piops_api_key anlegen, Wert = Pi-Key; dann redeploy")
    elif verdict == "MISMATCH":
        print("  fix: Studio-Secret piops_api_key auf den Pi-Key-Wert setzen; dann redeploy")
    else:
        print(
            "  fix: app-seitig -> App -> Modul api -> Secrets-Tab: "
            "PIOPS_API_KEY = secret:workspace:piops_api_key"
        )
        print(
            "       binden, MISTRAL_SECRETS_ENABLED=true pruefen, "
            "dann mistral apps deploy (Modul-Restart)"
        )

    if args.fix and pi_key:
        try:
            api_request(
                api_key, "POST", "/v1/secrets/values", {"name": PIPOPS_REF, "value": pi_key}
            )
            print("UPSERT via API ok")
        except urllib.error.HTTPError as exc:
            print("UPSERT via API HTTP", exc.code, "-> manuell im Studio setzen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import RunnerError
from .site_profiles import DEFAULT_HOST_KEY, _host_matches


class SiteCredentialStore:
    """Mapping layer `site_credentials.json` (B-49): host (or "default") -> credential_ref.

    Lets a job omit `auth.credential_ref` — the runner resolves it from the job URL's host
    (longest-suffix match wins, then "default"), exactly like site profiles (B-30) resolve
    logical value_refs. An explicit `credential_ref` in the job always wins. B-46 host
    scoping is enforced on the *resolved* ref. Names only — values stay in the encrypted
    credential store and are never printed or logged. Directory 0700, file 0600.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._file = root / "site_credentials.json"

    def ensure_private(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        if self._file.exists():
            os.chmod(self._file, 0o600)

    def load(self) -> dict[str, str]:
        if not self._file.exists():
            return {}
        data: object = json.loads(self._file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunnerError("site_credentials.json is malformed (expected JSON object)")
        return {str(host): str(ref) for host, ref in data.items()}

    def save(self, mapping: dict[str, str]) -> None:
        self.ensure_private()
        self._file.write_text(
            json.dumps(mapping, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        os.chmod(self._file, 0o600)

    def set_mapping(self, host: str, ref: str) -> None:
        mapping = self.load()
        mapping[host] = ref
        self.save(mapping)

    def delete_mapping(self, host: str) -> bool:
        mapping = self.load()
        if host not in mapping:
            return False
        del mapping[host]
        self.save(mapping)
        return True

    def resolve(self, host: str | None) -> str | None:
        """credential_ref for this host: longest-suffix match wins, then "default".
        None = no mapping (caller decides: explicit ref or reject)."""
        mapping = self.load()
        candidates = [h for h in mapping if h != DEFAULT_HOST_KEY and _host_matches(host, h)]
        candidates.sort(key=len, reverse=True)
        for host_key in [*candidates, DEFAULT_HOST_KEY]:
            if host_key in mapping:
                return mapping[host_key]
        return None

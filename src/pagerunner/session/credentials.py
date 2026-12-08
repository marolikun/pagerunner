from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from ..errors import CredentialMissing, RunnerError

logger = logging.getLogger("pagerunner.credentials")


@dataclass(frozen=True)
class Credential:
    username: str
    password: str


def vault_key_path(store_path: Path) -> Path:
    """Path of the Fernet key belonging to a store file: `<store>.key` next to it."""
    return store_path.parent / f"{store_path.stem}.key"


def load_or_create_vault_key(key_path: Path) -> bytes:
    """Load the Fernet vault key (create on first use). Key file is 0600, parent dir
    0700 — the same key encrypts the credential store and the profile backups (B-47)."""
    key_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(key_path.parent, 0o700)
    if key_path.exists():
        return key_path.read_bytes().strip()
    key = Fernet.generate_key()
    key_path.write_bytes(key + b"\n")
    os.chmod(key_path, 0o600)
    return key


class CredentialStore:
    """Encrypted-at-rest local credential store (Fernet / AES-GCM).

    The key lives next to the store as `<store>.key` (mode 0600) so the unattended Pi
    can unlock it at runtime; the store file itself is encrypted, mode 0600, directory
    0700. Values are decrypted only in memory while a job runs and are never logged,
    reported or screenshotted. The cloud only ever sees the `credential_ref` name.
    """

    def __init__(self, store_path: Path) -> None:
        self.store_path = store_path
        self.key_path = vault_key_path(store_path)

    def _ensure_key(self) -> bytes:
        return load_or_create_vault_key(self.key_path)

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.store_path.exists():
            return {}
        key = self._ensure_key()
        try:
            plain = Fernet(key).decrypt(self.store_path.read_bytes())
        except InvalidToken as exc:
            raise RunnerError(
                "credential store cannot be decrypted (wrong key or corrupted file)"
            ) from exc
        data: Any = json.loads(plain.decode("utf-8"))
        if not isinstance(data, dict):
            raise RunnerError("credential store is malformed")
        return data

    def _save(self, data: dict[str, dict[str, Any]]) -> None:
        key = self._ensure_key()
        encrypted = Fernet(key).encrypt(json.dumps(data).encode("utf-8"))
        tmp = self.store_path.with_suffix(".tmp")
        tmp.write_bytes(encrypted)
        tmp.replace(self.store_path)
        os.chmod(self.store_path, 0o600)

    def set(
        self,
        ref: str,
        username: str,
        password: str,
        *,
        allowed_hosts: list[str] | None = None,
    ) -> None:
        """Store a credential. B-46: `allowed_hosts` pins the hosts this credential may be
        used for (Key-Vault-style domain scoping); None keeps the entry's current scope
        (default for new entries: ["*"] = unscoped, backwards compatible)."""
        data = self._load()
        entry = data.get(ref) or {}
        if allowed_hosts is None:
            hosts = list(entry.get("allowed_hosts") or ["*"])
        else:
            hosts = list(allowed_hosts)
        data[ref] = {"username": username, "password": password, "allowed_hosts": hosts}
        self._save(data)
        logger.info("credential stored", extra={"credential_ref": ref})

    def allowed_hosts(self, ref: str) -> list[str] | None:
        """B-46: hosts this credential may be used for. None = ref unknown (runtime raises
        credential_missing). Legacy entries without the key are unscoped (["*"])."""
        entry = self._load().get(ref)
        if entry is None:
            return None
        hosts = entry.get("allowed_hosts")
        return list(hosts) if hosts else ["*"]

    def set_allowed_hosts(self, ref: str, hosts: list[str]) -> None:
        data = self._load()
        if ref not in data:
            raise CredentialMissing(f"credential_ref not present in local store: {ref}")
        data[ref]["allowed_hosts"] = list(hosts)
        self._save(data)
        logger.info("credential host scope updated", extra={"credential_ref": ref})

    def list_entries(self) -> dict[str, list[str]]:
        """ref -> allowed_hosts (names only, never values) for CLI listing."""
        return {ref: self.allowed_hosts(ref) or ["*"] for ref in self.list_refs()}

    def get(self, ref: str) -> Credential:
        entry = self._load().get(ref)
        if entry is None:
            raise CredentialMissing(f"credential_ref not present in local store: {ref}")
        return Credential(
            username=str(entry.get("username", "")), password=str(entry.get("password", ""))
        )

    def list_refs(self) -> list[str]:
        return sorted(self._load().keys())

    def delete(self, ref: str) -> bool:
        data = self._load()
        if ref not in data:
            return False
        del data[ref]
        self._save(data)
        logger.info("credential deleted", extra={"credential_ref": ref})
        return True

from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import ProfileValueMissing, RunnerError
from .site_profiles import SiteProfileStore

STANDARD_VALUE_REFS: dict[str, str] = {
    "salutation": "salutation (e.g. Mr/Ms)",
    "first_name": "first name",
    "last_name": "last name",
    "name": "full name",
    "street": "street and house number",
    "zip": "postal code",
    "city": "city",
    "country": "country",
    "email": "email address",
    "phone": "phone number",
    "message": "free text (e.g. message/petition body)",
}

VALUE_REF_ALIASES: dict[str, str] = {
    "anrede": "salutation",
    "vorname": "first_name",
    "nachname": "last_name",
    "adresse": "street",
    "strasse": "street",
    "straße": "street",
    "plz": "zip",
    "postleitzahl": "zip",
    "ort": "city",
    "land": "country",
    "mail": "email",
    "e-mail": "email",
    "telefon": "phone",
    "telefonnummer": "phone",
}


class ProfileStore:
    """Local protected store mapping `value_ref` names to personal values.

    The directory is created with mode 0700 and the value file with 0600.
    Values never leave the host; jobs only carry the reference names.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._file = root / "values.json"

    def ensure_private(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        if self._file.exists():
            os.chmod(self._file, 0o600)

    def _load_raw(self) -> dict[str, object]:
        if not self._file.exists():
            return {}
        data: object = json.loads(self._file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunnerError("profile value store is malformed (expected JSON object)")
        return data

    def load(self) -> dict[str, str]:
        """ref -> value. B-46: entries on disk may be plain strings (legacy) or objects
        {"value": ..., "allowed_hosts": [...]}; both normalize to ref -> value here."""
        out: dict[str, str] = {}
        for key, entry in self._load_raw().items():
            if isinstance(entry, dict):
                out[str(key)] = str(entry.get("value", ""))
            else:
                out[str(key)] = str(entry)
        return out

    def allowed_hosts(self, value_ref: str) -> list[str] | None:
        """B-46: hosts this value_ref may be used for (Key-Vault-style domain scoping).
        None = ref unknown (runtime raises profile_value_missing); legacy plain-string
        entries are unscoped (["*"]). Alias resolution applies like in get()."""
        raw = self._load_raw()
        entry: object = raw.get(value_ref)
        if entry is None:
            canonical = VALUE_REF_ALIASES.get(value_ref.lower())
            if canonical is not None:
                entry = raw.get(canonical)
        if entry is None:
            return None
        if isinstance(entry, dict):
            hosts = entry.get("allowed_hosts")
            return list(hosts) if hosts else ["*"]
        return ["*"]

    def add_allowed_host(self, value_ref: str, host: str) -> None:
        """B-61: ensure `host` is within the ref's allowed_hosts without touching the value.
        A global ('*') scope is kept as-is — an existing global value is never narrowed."""
        raw = self._load_raw()
        entry = raw.get(value_ref)
        if entry is None or not isinstance(entry, dict):
            return  # unknown ref or legacy plain-string entry (unscoped): nothing to widen
        hosts = list(entry.get("allowed_hosts") or ["*"])
        if hosts == ["*"] or host in hosts:
            return
        entry["allowed_hosts"] = [*hosts, host]
        raw[value_ref] = entry
        self.save(raw)

    def get(self, value_ref: str) -> str:
        values = self.load()
        if value_ref in values:
            return values[value_ref]
        canonical = VALUE_REF_ALIASES.get(value_ref.lower())
        if canonical is not None and canonical in values:
            return values[canonical]
        raise ProfileValueMissing(f"value_ref not present in local profile: {value_ref}")

    def get_resolved(
        self,
        value_ref: str,
        *,
        profile: str | None = None,
        host: str | None = None,
        site_profiles: SiteProfileStore | None = None,
    ) -> str:
        """Resolve a logical value_ref to a value, honoring a site profile (B-30).

        With `profile` set, the mapping layer decides which vault ref the logical name
        points at for this host; without a mapping entry it falls back to the direct
        (exact/alias) lookup — same as jobs without a profile. Values still never leave
        this store; only names travel in jobs/logs.
        """
        ref = value_ref
        if profile is not None:
            if site_profiles is None:
                raise RunnerError("internal error: profile job without site profile store")
            ref = site_profiles.resolve(profile, host, value_ref)
        return self.get(ref)

    def list_refs(self) -> list[str]:
        return sorted(self.load().keys())

    def set_value(
        self,
        value_ref: str,
        value: str,
        *,
        allowed_hosts: list[str] | None = None,
    ) -> None:
        """Store a value. B-46: `allowed_hosts` pins the hosts this value may be used for;
        None keeps the current scope (legacy/new entries default to ["*"] = unscoped)."""
        raw = self._load_raw()
        existing = raw.get(value_ref)
        if allowed_hosts is None:
            if isinstance(existing, dict):
                hosts = list(existing.get("allowed_hosts") or ["*"])
            else:
                hosts = ["*"]
        else:
            hosts = list(allowed_hosts)
        raw[value_ref] = {"value": value, "allowed_hosts": hosts}
        self.save(raw)

    def delete(self, value_ref: str) -> bool:
        raw = self._load_raw()
        if value_ref not in raw:
            return False
        del raw[value_ref]
        self.save(raw)
        return True

    def save(self, values: dict[str, object]) -> None:
        self.ensure_private()
        self._file.write_text(json.dumps(values, indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(self._file, 0o600)

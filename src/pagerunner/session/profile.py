from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import ProfileValueMissing, RunnerError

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

    def load(self) -> dict[str, str]:
        if not self._file.exists():
            return {}
        data: object = json.loads(self._file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunnerError("profile value store is malformed (expected JSON object)")
        return {str(key): str(value) for key, value in data.items()}

    def get(self, value_ref: str) -> str:
        values = self.load()
        if value_ref in values:
            return values[value_ref]
        canonical = VALUE_REF_ALIASES.get(value_ref.lower())
        if canonical is not None and canonical in values:
            return values[canonical]
        raise ProfileValueMissing(f"value_ref not present in local profile: {value_ref}")

    def list_refs(self) -> list[str]:
        return sorted(self.load().keys())

    def set_value(self, value_ref: str, value: str) -> None:
        values = self.load()
        values[value_ref] = value
        self.save(values)

    def delete(self, value_ref: str) -> bool:
        values = self.load()
        if value_ref not in values:
            return False
        del values[value_ref]
        self.save(values)
        return True

    def save(self, values: dict[str, str]) -> None:
        self.ensure_private()
        self._file.write_text(json.dumps(values, indent=2, ensure_ascii=False), encoding="utf-8")
        os.chmod(self._file, 0o600)

from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import ProfileValueMissing, RunnerError

DEFAULT_HOST_KEY = "default"


def _host_matches(host: str | None, entry: str) -> bool:
    if not host:
        return False
    host = host.lower()
    entry = entry.lower()
    return host == entry or host.endswith("." + entry)


class SiteProfileStore:
    """Mapping layer `site_profiles.json` (B-30): profile -> host (or "default") -> logical
    field name -> vault ref.

    Names only — values live exclusively in `values.json` (ProfileStore). The directory is
    created 0700 and the mapping file 0600; nothing here is ever logged or reported.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._file = root / "site_profiles.json"

    def ensure_private(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        if self._file.exists():
            os.chmod(self._file, 0o600)

    def load(self) -> dict[str, dict[str, dict[str, str]]]:
        if not self._file.exists():
            return {}
        data: object = json.loads(self._file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RunnerError("site_profiles.json is malformed (expected JSON object)")
        profiles: dict[str, dict[str, dict[str, str]]] = {}
        for profile, hosts in data.items():
            if not isinstance(hosts, dict):
                raise RunnerError(f"site_profiles.json: profile {profile!r} must map hosts")
            normalized_hosts: dict[str, dict[str, str]] = {}
            for host, mapping in hosts.items():
                if not isinstance(mapping, dict):
                    raise RunnerError(
                        f"site_profiles.json: host {host!r} of {profile!r} must map fields"
                    )
                normalized_hosts[str(host)] = {
                    str(logical): str(ref) for logical, ref in mapping.items()
                }
            profiles[str(profile)] = normalized_hosts
        return profiles

    def save(self, profiles: dict[str, dict[str, dict[str, str]]]) -> None:
        self.ensure_private()
        self._file.write_text(
            json.dumps(profiles, indent=2, ensure_ascii=False, sort_keys=True), encoding="utf-8"
        )
        os.chmod(self._file, 0o600)

    def list_profiles(self) -> list[str]:
        return sorted(self.load().keys())

    def set_mapping(self, profile: str, host: str, logical: str, ref: str) -> None:
        profiles = self.load()
        profiles.setdefault(profile, {}).setdefault(host, {})[logical] = ref
        self.save(profiles)

    def delete_mapping(self, profile: str, host: str, logical: str) -> bool:
        profiles = self.load()
        mapping = profiles.get(profile, {}).get(host, {})
        if logical not in mapping:
            return False
        del mapping[logical]
        if not mapping:
            del profiles[profile][host]
        if not profiles[profile]:
            del profiles[profile]
        self.save(profiles)
        return True

    def resolve(self, profile: str, host: str | None, logical: str) -> str:
        """Return the vault ref for (profile, host, logical).

        Longest-suffix host match wins (news.rp-online.de -> rp-online.de), then "default".
        No mapping for the field -> `logical` unchanged (normal direct/alias vault lookup,
        backwards compatible). Unknown profile -> ProfileValueMissing (fail fast, no leak).
        """
        profiles = self.load()
        if profile not in profiles:
            raise ProfileValueMissing(
                f"unknown site profile: {profile}", details={"profile": profile}
            )
        hosts = profiles[profile]
        candidates = [h for h in hosts if h != DEFAULT_HOST_KEY and _host_matches(host, h)]
        candidates.sort(key=len, reverse=True)
        for host_key in [*candidates, DEFAULT_HOST_KEY]:
            mapping = hosts.get(host_key)
            if mapping and logical in mapping:
                return mapping[logical]
        return logical

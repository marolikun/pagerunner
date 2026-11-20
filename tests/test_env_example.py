from __future__ import annotations

from pathlib import Path

ENV_EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "env.example"


def _assigned_keys() -> list[str]:
    keys: list[str] = []
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        keys.append(stripped.split("=", 1)[0].strip())
    return keys


def test_env_example_has_no_duplicate_keys() -> None:
    """Guard the systemd EnvironmentFile trap: on duplicated keys the LAST entry wins,
    so the template must never ship (or gain) a duplicate assignment."""
    keys = _assigned_keys()
    assert keys, "env.example should contain active assignments"
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    assert duplicates == []


def test_env_example_keys_are_namespaced() -> None:
    for key in _assigned_keys():
        assert key.startswith(("PAGE_RUNNER_", "PLAYWRIGHT_")), key

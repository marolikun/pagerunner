# Security Policy

## Scope

PageRunner is an **outbound-only** local runner: it opens no inbound ports. The only
socket it listens on is the health endpoint, bound to loopback (`127.0.0.1`) and
enforced in code (`PAGE_RUNNER_HEALTH_HOST` is validated at startup).

Secrets (e.g. `PAGE_RUNNER_API_KEY`) live only in the environment or a `0600` env file
on the host — never in code, jobs, logs or git history. Personal data lives only in the
local protected profile directory (mode `0700`, value store `0600`); jobs reference
values exclusively via `value_ref`.

Login credentials (stage C2, opt-in via `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true`) live only in
the **encrypted local credential store** (`PAGE_RUNNER_CREDENTIALS_STORE`, default
`<state_dir>/credentials.enc`, Fernet/AES-GCM) with its key file next to it (`0600`).
Jobs reference them via `credential_ref`; the orchestrator/cloud never receives
plaintext. Values are decrypted only in memory during a job, are never logged or
reported, and password fields are masked in screenshots. Manage them with
`python -m pagerunner credentials set|list|delete <ref>` (interactive, no echo) — only ever
directly on the Pi, never via chat, agents or git. Synthetic values only in the repo
(`examples/profile_store.example.json`); real values only in the local profile store.

Stage C1 (banking, payments, credit cards) is always rejected during inbound validation,
even for login jobs.

## Reporting a vulnerability

Please report suspected vulnerabilities via a **private security advisory**:
Repository → Security → Advisories → "Report a vulnerability". Do not open public
issues for security reports.

## Supported versions

Only the `main` branch (pre-1.0 project) receives security fixes. Dependencies are
pinned (`requirements.txt` / `requirements-dev.txt`) and watched by Dependabot.

## Hardening measures in this repository

- CI runs ruff, black, mypy, pytest (incl. browser integration tests), coverage and a
  gitleaks secret scan on every push/PR; the CI token is read-only.
- Pre-commit hooks include `detect-private-key` and `detect-aws-credentials`.
- Branch protection on `main` (pull request + required status check `unit` (workflow `ci`), no force
  pushes, no deletions) is configured in repository settings.
- The browser session runs with a normal user agent, `navigator.webdriver` neutralized
  and a persistent local profile; all reporting is outbound HTTPS with bearer auth.

See [docs/architecture.md](docs/architecture.md) §6 for the full security model.

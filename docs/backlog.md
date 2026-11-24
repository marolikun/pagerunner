# Backlog (product-owner view)

Prioritized discussion basis. Status values: `done`, `next`, `planned`, `parked`.
Priorities: P0 = needed for the current milestone to be trustworthy, P1 = next
milestone, P2 = later, P3 = idea/parked.

## Done

| ID | Priority | Item | Status |
| --- | --- | --- | --- |
| B-01 | P0 | MVP-1: runner core on `main` — contracts, validator, executor, reporter, health, tests, CI green | done |
| B-02 | P0 | Repo hardening for external review: LICENSE, SECURITY.md, CONTRIBUTING.md, templates, runbook, gitleaks + coverage in CI | done |
| B-03 | P0 | Result outbox (no result lost on network failure) + job idempotency (`processed.json`) | done |
| B-10 | P0 | Login feature (stage C2): encrypted local credential store (Fernet/AES-GCM, key `0600`), `auth` block in job schema, login step, screenshot masking of password fields, policy flags `PAGE_RUNNER_ALLOW_LOGIN_JOBS` (default false) + `PAGE_RUNNER_ALLOWED_HOSTS` (default `["*"]`); C1 banking/payment always blocked; mock login page + tests | done |
| B-13 | P1 | Credential-usage audit log: `credential_ref` + timestamp only, never values (shipped with B-10) | done |
| B-11 | P0 | Pi in Betrieb: PageRunner installiert und lauffähig (PO confirmation); acceptance checks per runbook still to be reported back | done |
| B-29 | P0 | Local orchestrator into the repo (bridge): `tools/local_orchestrator.py` (contract paths `/jobs/next` + `/results`, hot-drop `incoming/`, visible claim in `active/`, timestamped collision-free `results/`, contract-schema validation, constant-time token from `0600` env file, loopback-only) + `deploy/local-orchestrator.service` + contract tests; fixes from briefing v2: `.coverage` untracked + gitignore, runbook xvfb/env-duplicate/Pi-facts, mock screenshot naming | done |

## MVP-2 (current milestone)

| ID | Priority | Item | Status | Notes |
| --- | --- | --- | --- | --- |
| B-28 | P0 | **Orchestrator-Queue (Mistral-Cloud)** — top of the list: cloud-side endpoints per `docs/orchestrator-api.md` (chat/e-mail/Slack → job JSON in queue); Pi side only wires env vars. Repo delivers: contract + JSON schemas (`docs/contracts/`) + reference mock (`tools/mock_orchestrator.py`) + contract test | next | **Option A decided; app `pagerunner-orchestrator` DEPLOYED to production 2026-11-21** (run succeeded, migration applied, healthy). Pi switch is now one command: `sudo bash /opt/pagerunner/tools/pi-cloud-switch.sh` (pulls code, resolves both keys automatically, writes `/etc/pagerunner/env`, contract-gates the live app, restarts only on PASSED — see runbook §7). Remaining: set app secrets (MISTRAL_API_KEY + ORCH_API_KEY) in Studio + run that one command on the Pi |
| B-12 | P1 | Hard per-job watchdog timeout (process-level kill of a hanging browser, beyond Playwright timeouts) | planned | protects against stuck pages |

## Later milestones

| ID | Priority | Item | Status | Notes |
| --- | --- | --- | --- | --- |
| B-20 | P1 | More field actions: select dropdown, radio, date picker | planned | extends `FormField.action` |
| B-21 | P2 | New job types: `monitor` (page check → diff/report), multi-step petition flow | planned | reuses executor steps |
| B-22 | P2 | Concurrency > 1 (`PAGE_RUNNER_MAX_CONCURRENCY`) with isolated browser contexts | planned | MVP runs 1 job at a time by design |
| B-23 | P2 | TPM2 sealing of the credential-store key (hardware-bound) | planned | after B-10; Pi needs a TPM HAT |
| B-24 | P2 | Go public: enable Secret Scanning/push protection (free for public), community health files, announcement | planned | repo is already public-ready (no personal data in history) |
| B-25 | P3 | Optional OS-keyring backend for the credential store (SecretService) when a desktop session exists | parked | headless Pi uses the encrypted-file backend |
| B-26 | P3 | Image-captcha solving attempt with strict limits; otherwise stage B | parked | never loop against bot detection |
| B-27 | P3 | Politeness config: minimum delay between jobs / per-host rate limits | parked | good-citizen behaviour |
| B-30 | P1 | **Site-Profile**: pro Webseite passendes Wertepaar wählen (Alias vs. Haupt-Mail, privat vs. Arbeit) — Mapping-Layer `site_profiles.json` + optionales Job-Feld `profile`; Werte bleiben im Pi-Vault, Jobs/Chat tragen nur Namen (`value_ref` logisch, Auflösung auf dem Pi). Konzept fertig: [site-profiles.md](site-profiles.md) | planned | nach Formular-Live-Test; abwärtskompatibel (ohne `profile` wie heute); Rohwert-Override im Job bleibt verboten |

## Dependency policy (PO decision 2026-11-17)

Always use current, maintained library versions (future-proof, robust, secure,
updatable). All dependencies are pinned to exact current versions in
`requirements.txt` / `requirements-dev.txt`; Dependabot proposes weekly updates
(including majors — each is validated by the full CI before merge). CI actions and
pre-commit hooks are pinned to current tags.

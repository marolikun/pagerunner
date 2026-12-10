# PageRunner

[![ci](https://github.com/marolikun/pagerunner/actions/workflows/ci.yml/badge.svg)](https://github.com/marolikun/pagerunner/actions/workflows/ci.yml)

Outbound-only local browser-automation runner written in Python (Playwright/Chromium).
It executes web jobs (e.g. form submissions) on behalf of a user and reports the result
back to an orchestrator. Every connection is initiated by the runner — there are
**no inbound ports** and the runner is never publicly reachable.

## Architecture principles

- **Outbound-only**: job polling, result reporting and all web traffic are initiated by
  the runner itself. No listening sockets except a loopback-only health endpoint.
- **Defined contracts**: jobs and results are validated JSON schemas
  (see `src/pagerunner/models/`). No chat tooling is used as a transport.
- **Autonomy stages**:
  - Stage A (default): fill and submit defined forms automatically and verify success.
  - Stage B: at captcha gates or bot-detection signs the runner aborts and reports
    `stage_b_required` — the user finishes the step on their own device.
  - Stage C1 (banking/payment/credential fields) is always rejected at inbound validation,
    before any browser is started. Stage C2 (login) is opt-in via
    `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` + `PAGE_RUNNER_ALLOWED_HOSTS` (see below).
- **Secrets** only via environment / secret store — never in code, jobs, logs or git
  history.
- **Personal data** lives only in the local protected browser profile
  (`values.json`, directory mode `0700`); jobs reference values via `value_ref` only.
- **Headful under Xvfb** with a persistent Chromium profile, a normal user agent and
  `navigator.webdriver` neutralized, plus randomized human-like timing.

## Quickstart (15 minutes)

Prerequisites: Python 3.12+ and pip. On Raspberry Pi OS additionally:

```bash
sudo apt-get update
python3 -m playwright install --with-deps chromium   # after the venv step below
sudo apt-get install -y xvfb                          # for headful-under-Xvfb
```

```bash
git clone https://github.com/marolikun/pagerunner.git
cd pagerunner
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -e .
python -m playwright install chromium
```

Run the MVP end-to-end against the bundled mock site (fully offline, synthetic data):

```bash
# terminal 1: serve the mock site on 127.0.0.1
python -m http.server 8765 --bind 127.0.0.1 --directory mocksite

# terminal 2: local profile store with synthetic values
mkdir -p data/profile
cp examples/profile_store.example.json data/profile/values.json

# terminal 3: execute one job
PAGE_RUNNER_PROFILE_DIR="$PWD/data/profile" \
PAGE_RUNNER_ARTIFACT_DIR="$PWD/artifacts" \
python -m pagerunner --job-file examples/job_mock_success.json   # on a headless host prefix with: xvfb-run -a
```

Expected output: a JSON result with `"status": "success"` and a screenshot under
`artifacts/`. `examples/job_mock_captcha.json` demonstrates the `stage_b_required`
path, a job with a broken selector demonstrates `selector_not_found`.

## Configuration

Everything is configured via environment variables — see
[`examples/env.example`](examples/env.example). Never commit real values.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PAGE_RUNNER_JOB_ENDPOINT` | — | URL polled for the next job (outbound GET) |
| `PAGE_RUNNER_RESULT_ENDPOINT` | — | URL results (JSON + screenshot) are posted to |
| `PAGE_RUNNER_API_KEY` | — | Bearer token for both endpoints (contract auth, secret) |
| `PAGE_RUNNER_GATEWAY_API_KEY` | — | Mistral workspace API key sent as `X-Api-Key` — only needed when the orchestrator is a Mistral App (platform gateway auth); local bridges ignore it |
| `PAGE_RUNNER_PROFILE_DIR` | `~/.local/share/pagerunner/profile` | Vault (`values.json`, `site_profiles.json`, `site_credentials.json`) + persistentes Chromium-Profil (`chromium/`); dir `0700`, files `0600` |
| `PAGE_RUNNER_ARTIFACT_DIR` | `~/.local/share/pagerunner/artifacts` | Screenshots / evidence |
| `PAGE_RUNNER_OUTBOX_DIR` | `~/.local/share/pagerunner/outbox` | Local spool: results that could not be reported are stored here and retried automatically |
| `PAGE_RUNNER_STATE_DIR` | `~/.local/share/pagerunner/state` | Idempotency store (`processed.json`, mode `0600`) — completed `job_id`s are not executed twice |
| `PAGE_RUNNER_CREDENTIALS_STORE` | `<state_dir>/credentials.enc` | Encrypted local credential store for login jobs (Fernet/AES-GCM; key file `0600`) |
| `PAGE_RUNNER_ALLOW_LOGIN_JOBS` | `false` | Opt-in for stage C2 login jobs — keep `false` unless needed |
| `PAGE_RUNNER_ALLOWED_HOSTS` | `*` | Host allowlist for login jobs (`*` = all; e.g. `home.local,192.168.1.10` to restrict) |

## Login jobs (stage C2) and credentials

Login jobs carry an `auth` block with selectors and a `credential_ref` — never a
password (see `examples/job_mock_login.json`). Credentials are stored **encrypted on
the Pi only** and managed interactively (no echo, never in shell history or logs):

```bash
python -m pagerunner credentials set homeassistant   # prompts for username/password
python -m pagerunner credentials list                  # refs only
python -m pagerunner credentials delete homeassistant
```

Enable login jobs with `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` and restrict targets with
`PAGE_RUNNER_ALLOWED_HOSTS`. Banking/payment targets are always rejected (stage C1).
Password fields listed in `auth.mask_selectors` are masked in screenshots.
| `PAGE_RUNNER_HEADLESS` | `false` | `true` for headless; default is headful under Xvfb |
| `PAGE_RUNNER_MAX_CONCURRENCY` | `1` | Parallel job workers (B-22); each worker uses its own persistent browser profile (`chromium`, `chromium-w1`, …) — never two browsers on one profile |
| `PAGE_RUNNER_OVERLAY_LIBRARY_FILE` | repo-shipped `data/overlay_selectors.txt` | Extra cookie/overlay selector library for the accept-all click |
| `PAGE_RUNNER_LEARNED_SELECTORS_FILE` | `<state_dir>/learned_overlay_selectors.txt` | Selectors the runner learns at runtime are appended here |
| `PAGE_RUNNER_JOB_TIMEOUT_S` | `300` | Per-job timeout (seconds) |
| `PAGE_RUNNER_POLL_INTERVAL_S` | `5` | Job poll interval (seconds) |
| `PAGE_RUNNER_HEALTH_HOST` | `127.0.0.1` | Loopback only — enforced at startup |
| `PAGE_RUNNER_HEALTH_PORT` | `8080` | Health endpoint port |
| `PAGE_RUNNER_BOT_WALL_PATTERNS_FILE` | repo-shipped `data/bot_wall_patterns.txt` | Extra bot-wall/captcha patterns (B-36; `url:`/`text:` lines, read-only) |
| `PAGE_RUNNER_ARTIFACT_RETENTION_DAYS` | `90` | Evidence retention (B-44): artifacts older than this are pruned by `artifacts prune` / the daily timer; `0` = off |
| `PAGE_RUNNER_PROFILE_BACKUP_DIR` | `<state_dir>/profile-backups` | Where encrypted profile backups (B-47/B-68) are stored |
| `PAGE_RUNNER_PROFILE_BACKUP_KEEP` | `4` | How many profile backups to keep (`0` = keep all) |
| `PAGE_RUNNER_MIN_JOB_DELAY_S` | `0` | Politeness (B-27): minimum delay in seconds between job starts, global; `0` = off |
| `PAGE_RUNNER_PER_HOST_DELAY_S` | `0` | Politeness (B-27): minimum delay in seconds between two jobs targeting the same host (persisted in `<state_dir>/politeness.json`, survives restarts, thread-safe across workers); `0` = off |

## Monitoring jobs (B-21, `type: "monitor"`)

A monitor job navigates (optional `auth`, stage C2 like browse jobs), reads the watched
content and compares it with a baseline stored **on the Pi** (`<state_dir>/monitor/<job_id>.<what>.txt`, 0600):

```json
{"job_id": "prices-0042", "type": "monitor", "url": "https://example.com/prices",
 "watch_name": "prices", "watch_selector": "#price-list", "watch_what": "text", "timeout_s": 60}
```

`watch_name` is the **stable baseline key** across polls: every enqueue needs a fresh
`job_id` (intake answers 409 on duplicates), so the baseline is keyed by `watch_name`
(default: `job_id` for one-shot runs). Without it every poll would create a new baseline.

- `watch_selector` optional (default: whole page); `watch_what` = `text` (default) or `html`;
  `watch_max_chars` clamps the compared content (default 100000); `reset_baseline: true`
  re-stores the baseline on the next run.
- Result: `status: "success"` with `details.monitor = {changed, baseline_created, chars,
  sha256, baseline_sha256, diff_lines, baseline_path, ...}` — **hashes and counts only,
  never page content** (the watched page may be a post-login LAN page). First run stores
  the baseline (`baseline_created: true`, `changed: false`).
- The evidence screenshot is captured as usual. Bot walls are detected as everywhere
  (B-36). Intake needs no alias: `type: "monitor"` passes through unchanged.

## Parallel jobs (B-22)

Set `PAGE_RUNNER_MAX_CONCURRENCY=2` (or more) in `/etc/pagerunner/env` to run that many
jobs in parallel. Each daemon worker polls independently (the claim is atomic), runs its
job on its **own persistent browser profile** (`<profile_dir>/chromium-w<i>`; worker 0
keeps `chromium`), and reports the result — job idempotency (`processed.json`), the
outbox and the health counters are synchronized across workers. Default `1` keeps the
classic sequential behaviour.

## Running as a systemd service

```bash
sudo useradd --system --home /var/lib/pagerunner --shell /usr/sbin/nologin pagerunner
sudo mkdir -p /opt/pagerunner /etc/pagerunner /var/lib/pagerunner
# deploy the code (git pull in place, see "Updating")
sudo cp examples/env.example /etc/pagerunner/env    # then fill in real values
sudo chown root:pagerunner /etc/pagerunner/env
sudo chmod 600 /etc/pagerunner/env
sudo cp deploy/pagerunner.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pagerunner
journalctl -u pagerunner -f                          # structured JSON logs
```

The unit runs the runner via `xvfb-run` (headful Chromium), restarts on failure and
uses `KillMode=mixed` so hanging Chromium child processes are cleaned up on stop.

**Reliability:** if the result endpoint is unreachable, the result JSON is spooled in
the outbox directory and re-sent on the next poll cycle or at startup — no result is
lost. Completed `job_id`s are recorded in the state directory (idempotent execution).
The health endpoint reports `outbox_pending`.

## Security checks

- Verify that no inbound listener exists:
  `ss -tlnp | grep pagerunner` must only ever show `127.0.0.1:8080` (health).
  The runner itself opens no server port. The only intentional non-loopback listener on
  the host is sshd (`0.0.0.0:22`) for admin access from the home LAN — optionally harden
  it (bind to the LAN address or add a firewall rule).
- The health endpoint refuses non-loopback bind addresses at startup
  (see `PAGE_RUNNER_HEALTH_HOST`).
- Secrets live in `/etc/pagerunner/env` (`0600`, root-owned) or the environment —
  never in the repo. Pre-commit hooks include `detect-private-key` and
  `detect-aws-credentials`.
- Stage C jobs (login/banking/payment/credential fields) are rejected during inbound
  validation, before any browser is launched.

## Development

```bash
make setup              # venv + dev deps + editable install (or: pip install -r requirements-dev.txt && pip install -e .)
pre-commit install
make lint && make format && make type
make test               # unit tests (no browser needed)
make test-all           # + integration tests against mocksite/ (needs chromium)
```

Or without make: `ruff check . && black --check . && mypy && pytest -q`.

Tests marked `integration` (`pytest -m integration`) run the executor end-to-end
against `mocksite/` and need a Playwright chromium build; they are skipped
automatically when chromium is unavailable. CI runs the full suite: the required `unit`
job on GitHub-hosted runners, the non-blocking `integration` job on a **self-hosted runner
on the Pi** (label `pi`, see `docs/runbook.md` §10, B-64) — outbound-only, so it fits the
architecture.

## Repository layout

```
├── src/pagerunner/        # the runner package
│   ├── models/            # job + result JSON contracts (pydantic)
│   ├── inbound/           # job polling + validation (stage C rejection)
│   ├── executor/          # Playwright session, steps, overlays, bot-wall detection (botwalls.py)
│   ├── session/           # protected local profile / value store / credentials / processed-jobs state
│   ├── maintenance.py     # artifact retention (B-44); backup.py — encrypted profile backups (B-47/B-68)
│   ├── report/            # result reporting (JSON + screenshot)
│   ├── health.py          # loopback-only health endpoint
│   └── runner.py          # per-job orchestration + error taxonomy mapping
├── tests/                 # unit tests + integration smoke tests
├── mocksite/              # local mock site for offline end-to-end tests
├── examples/              # example jobs, env template, synthetic profile store
├── deploy/                # systemd unit
└── docs/architecture.md   # living architecture documentation
```

## Updating

```bash
cd /opt/pagerunner
sudo git pull
sudo systemctl restart pagerunner
```

## Documentation

- [AGENTS.md](AGENTS.md) — agent-facing guide: golden rules, commands, layout, workflow
- [docs/product.md](docs/product.md) — confirmed purpose, use cases, non-goals, autonomy stages
- [docs/backlog.md](docs/backlog.md) — prioritized backlog (PO discussion basis)
- [docs/roadmap.md](docs/roadmap.md) — business-readable roadmap (plain language)
- [docs/architecture.md](docs/architecture.md) — components, job/result contracts, autonomy stages, error taxonomy, security model
- [docs/runbook.md](docs/runbook.md) — step-by-step setup and verification on the Raspberry Pi (incl. `ss -tlnp` check and acceptance criteria)
- [docs/usage-pi.md](docs/usage-pi.md) — day-2 usage on the Pi: SSH access, GUI on demand, iPad remote desktop (Jump Desktop + loopback-only wayvnc), desktop launchers, profile values, updates (sanitized — no personal data)
- [docs/orchestrator-api.md](docs/orchestrator-api.md) — the two-endpoint contract with the Mistral cloud (`/jobs/next`, `/results`) + JSON schemas in `docs/contracts/`; reference mock: `tools/mock_orchestrator.py`, local bridge queue: `tools/local_orchestrator.py`
- [docs/cloud-orchestrator.md](docs/cloud-orchestrator.md) — build plan for the Mistral-side cloud queue (B-28)
- [docs/azure-vs-pagerunner.md](docs/azure-vs-pagerunner.md) — delta/gap analysis: Azure Playwright Workspaces/BAT vs. PageRunner on the Pi (B-38)
- [docs/agent-task-loop.md](docs/agent-task-loop.md) — B-48 concept A: agent-guided task loop (iterative browse jobs with extract/readback) incl. guardrails + prompt template
- [docs/piops-integration.md](docs/piops-integration.md) — sister project PiOps (host agent on the same Pi): interface brief and coupling points (P-24, P-32, B-59/B-21)
- [CONTRIBUTING.md](CONTRIBUTING.md) — development workflow, code style, testing rules
- [SECURITY.md](SECURITY.md) — security policy and how to report vulnerabilities
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) — community code of conduct (Contributor Covenant 2.1)
- [examples/](examples/) — example jobs, env template, synthetic profile store

See [docs/architecture.md](docs/architecture.md) for contracts, the error taxonomy and
the security model.

## License

[MIT License](LICENSE) — © 2026 PageRunner contributors.

## Code of Conduct

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Security reports: private advisory, see [SECURITY.md](SECURITY.md).

# AGENTS.md — working on PageRunner with an agent

PageRunner is an **outbound-only** local browser-automation runner (Python 3.12+,
Playwright/Chromium) that runs on a Raspberry Pi in a home network. It polls a job
queue, executes web jobs (form fills, screenshots, opt-in logins) in a real browser and
reports results (JSON + screenshot) back. The cloud side is a separate repository
(`marolikun/pagerunner-orchestrator`, a Mistral App); the contract between them is
frozen in `docs/orchestrator-api.md` + `docs/contracts/*.json`.

## Golden rules (non-negotiable)

- **Outbound-only**: the runner opens no inbound port; the only listener is the health
  endpoint on `127.0.0.1` (enforced in code). Never add a listener.
- **No secrets in code, git, logs, jobs or chat**: secrets only via env / `0600` env file;
  personal data only in the local protected profile store — jobs carry `value_ref` names,
  never values. Test fixtures are synthetic (`.invalid` domains) only.
- **Stage C1 (banking/payment/credential fields) is always rejected** in
  `src/pagerunner/inbound/validator.py`; stage C2 (login) stays opt-in
  (`PAGE_RUNNER_ALLOW_LOGIN_JOBS=false` default). Extend validator tests when touching it.
- **Contracts are frozen**: changes to `docs/contracts/` or `docs/orchestrator-api.md`
  require a coordinated PR in both repos (`pagerunner` + `pagerunner-orchestrator`).
- Every behavior change needs a test; error-taxonomy changes need a parametrized test in
  `tests/test_errors.py`. Python 3.12+, full type hints, `mypy` clean, ruff+black
  (line length 100).

## Commands

```bash
make setup                 # venv + dev deps + editable install (Python 3.12+)
make lint && make format && make type
make test                  # unit tests (no browser needed)
make test-all              # + integration tests against mocksite/ (needs chromium)
make mock                  # serve mocksite on 127.0.0.1:8765
make run-once              # run examples/job_mock_success.json locally (xvfb-run on headless)
pre-commit install         # ruff, black, mypy, secret scanners
```

## Layout

- `src/pagerunner/` — `models/` (pydantic contracts), `inbound/` (polling + validation),
  `executor/` (Playwright session, steps), `session/` (profile value store, encrypted
  credentials), `report/` (result + outbox), `health.py` (loopback), `runner.py`
- `tests/` — unit + integration (`pytest -m integration`); `mocksite/` — offline target site
- `examples/` — example jobs, `env.example`, synthetic `profile_store.example.json`
- `deploy/` — systemd units; `tools/` — operator scripts (`update-pagerunner.sh`,
  `pi-cloud-switch.sh`, `contract_check.py`, …); `docs/` — runbook, architecture, backlog

## Pi operations (runbook is authoritative)

See `docs/runbook.md`: install (§1), secrets (§2), profile store (§3), service
start/stop (§4/§6), acceptance checks incl. `ss -tlnp` (§5), update via
`bash /opt/pagerunner/tools/update-pagerunner.sh` (§6), cloud wiring via
`tools/pi-cloud-switch.sh` (§7), troubleshooting (§9).

## Workflow

Feature branch `vibe/<short-slug>`, Conventional Commits (`feat:`/`fix:`/`docs:`/…), PR
against `main` with the PR template; CI must be green — the required `unit` job
(ruff, black, mypy, pytest `-m "not integration"` with coverage gate, gitleaks; ~4 min, no
chromium) runs on PRs and main; browser integration tests run in a separate NON-BLOCKING
`integration` job on main pushes only (headful under `xvfb-run`, B-60); merge via squash.
See `CONTRIBUTING.md`.

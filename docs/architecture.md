# PageRunner — Architecture

Living documentation. Keep this file in sync with the code.

## 1. Mission and scope

PageRunner is a local, outbound-only browser-automation runner. An external orchestrator
hands it jobs (JSON), the runner executes them with Playwright/Chromium in a persistent,
protected local profile and reports results (JSON + screenshot) back. The runner is
deterministic and needs no LLM at runtime.

Non-goals: logins, banking, payments, mass operation/scraping, public reachability,
inbound ports, LLM at runtime.

## 2. Component overview

```
                 ┌──────────────────────────────────────────────┐
                 │                  PageRunner                   │
   orchestrator  │  inbound.poller ──► inbound.validator        │
   (external) ──►│       │                  │ stage C reject   │──► result (rejected)
   GET jobs     │       ▼                  ▼                  │
   (outbound)   │  runner.run_job ──► executor (Playwright)   │
                │       │  BrowserSession (persistent profile)│
                │       │  steps.form_submit: cookie banner,    │
                │       │  fill fields, captcha gate, submit,   │
                │       │  verify success text/URL               │
                │       ▼                  │                  │
                │  report.reporter ────────┘                  │
   POST result  │  health (loopback only)                      │
   (outbound) ◄─┘                                          │
                 └──────────────────────────────────────────────┘
                          │ all arrows point OUT of the runner
```

| Component | Module | Responsibility |
| --- | --- | --- |
| Job inbound | `inbound/poller.py` | Outbound GET of the next job; network errors → `network_error` with backoff |
| Validation | `inbound/validator.py` | Schema validation + stage C rejection (login/banking/payment/credentials), HTTPS-only except localhost |
| Orchestration | `runner.py` | Per-job lifecycle, retry policy, taxonomy → status mapping, screenshot capture, hard per-job watchdog (B-12: after `timeout_s` + 30 s grace the browser child processes are SIGKILLed and the job is reported as `timeout`; B-42: only a *fired* watchdog remaps the taxonomy — a plain step failure keeps its own taxonomy, evidence screenshots are bounded (30 s success / 10 s error path, best-effort) so a modal page cannot hang the error path, and the remap preserves `details` incl. `original_taxonomy`; B-35: `screenshot_selector` clippt den Evidence-Screenshot auf das erste sichtbare Element (Wait gedeckelt auf 10 s, Fallback auf Seiten-Screenshot)) |
| Executor | `executor/` | Persistent Chromium context (headful under Xvfb), anti-detect init script, human-like timing, `login` step (stage C2) + `form_submit` steps with per-step verification + `browse` step lists (B-37); password fields masked in screenshots |
| Session | `session/profile.py`, `session/credentials.py` | Value store (`values.json`) and encrypted credential store (`credentials.enc` + `.key`, Fernet/AES-GCM, dir `0700`, files `0600`); jobs only carry `value_ref` / `credential_ref`; B-46: per-entry `allowed_hosts` (domain scoping, Key-Vault-style) enforced pre-launch with taxonomy `ref_host_not_allowed`; B-49: `site_credentials.json` host→credential_ref mapping, `auth.credential_ref` optional (longest-suffix, then `default`; explicit wins); B-51: `executor/steps/session.py` releases the device session after auth jobs (`logout_url`/`logout_selector`, best-effort incl. before the watchdog kill, `isolate_session` drops the host's cookies; outcome in `Result.session_released`); B-55: ref names share one pattern (`REF_NAME_PATTERN`) between job schema and CLI; B-56: taxonomy `session_blocked` when the login form is missing and the page shows an active-session marker |
| Reporting | `report/reporter.py`, `report/outbox.py` | Outbound POST of result JSON + screenshot (multipart); on failure the result is spooled in the local outbox (`PAGE_RUNNER_OUTBOX_DIR`) and retried on the next cycle/startup — no result is lost |
| State | `session/state.py` | `processed.json` (mode `0600`): terminal results per `job_id`, so re-delivered jobs are not executed twice (idempotent) |
| Health | `health.py` | `GET /health` on loopback only (host enforced in config) |

## 3. Contracts

### Job (inbound, validated by `models/job.py`)

```json
{
  "job_id": "mock-success-0001",
  "type": "form_submit",
  "url": "https://example.org/form",
  "cookie_banner_selector": "#cookie-accept",
  "fields": [
    {"selector": "#name", "value_ref": "name", "action": "fill"},
    {"selector": "#tos", "value_ref": "tos_accepted", "action": "check"},
    {"selector": "#country", "value_ref": "country", "action": "select"},
    {"selector": "#contact-mail", "action": "radio"},
    {"selector": "#birthdate", "value_ref": "birthdate", "action": "date"}
  ],
  "submit_selector": "#submit",
  "success_text": "Thank you",
  "captcha": {"selector": "#captcha-box", "kind": "checkbox", "challenge_selector": "#captcha-challenge"},
  "timeout_s": 120
}
```

- `value_ref` never contains the value itself; it is resolved locally from
  `<profile_dir>/values.json`. Canonical names for common form blocks live in
  `STANDARD_VALUE_REFS` (`session/profile.py`), with case-insensitive aliases in
  `VALUE_REF_ALIASES` (e.g. `vorname` → `first_name`); an exact key always wins over an alias.
- `FormField.action` (B-20): `fill` (human-like typing) / `check` / `select` (dropdown by
  option value, fallback to label) / `date` (input[type=date], `YYYY-MM-DD`) — all verified
  after the action (`input_value` / selected option / `is_checked`); `radio` needs no
  `value_ref`, the selector picks the input, verified via `is_checked`.
- Optional job field `profile` (B-30, site profiles): a name from
  `<profile_dir>/site_profiles.json` (`0600`, names only). Resolution happens on the Pi:
  profile + host of the job URL (longest-suffix match, else `"default"`) → vault ref →
  value via the normal lookup. No mapping entry → direct lookup (backwards compatible);
  unknown profile → `profile_value_missing`. Jobs/chat/cloud carry names only, never values.
- At least one of `success_text` / `success_url_contains` is required for `form_submit`
  jobs — every job must be verifiable (browse jobs verify per step; the signals are
  optional there).

### Browse jobs (`type: "browse"`, B-37; B-57 frame steps)

- B-57 (F-08): steps may target a frame via `step.frame` (name / index / URL substring) —
  `click`/`check`/`fill`/`wait_for_selector`/`wait_for_text`/`scroll`/`extract` resolve their
  locators in that frame (`_resolve_frame` in `executor/steps/browse.py`), so frameset/iframe
  device UIs (e.g. manageable switches) are fully automatable within one job session;
  `extract` also supports `offset` beyond the preview cap.

Multi-step navigation (e.g. section → search → article → screenshot). The `steps` list
runs after navigate → optional `auth` login (C2) → cookie-banner accept; every step is
verified (`fill` re-reads the input, `check` re-reads the checkbox, `wait_for_*` wait for
visibility/text). `goto` step URLs get the same policy as the job URL (C1 rejection, plain
HTTP only for loopback/private hosts). The runner always captures a screenshot (success and
failure), so a `screenshot` step is an accepted no-op marker. B-40: an `extract` step
(`what: "text"|"html"`, optional `selector` subtree, `max_chars` clamp) reads back page text
or HTML without relying on screenshots — full clamped text goes to
`artifacts/<job_id>.extract.txt` on the Pi, the result carries `details.extracts[]`
(step/what/chars/truncated/path + short `preview`). Full requirement:
[browse-jobs.md](browse-jobs.md); example: `examples/job_mock_browse.json`.

Step actions: `goto` (url), `click` (selector), `fill` (selector + `value_ref`), `check`
(selector), `wait_for_selector` (selector), `wait_for_text` (text), `scroll` (optional
selector), `screenshot`, `press` (key); each step accepts an optional `timeout_s` override.

### Result (outbound, `models/result.py`)

```json
{
  "job_id": "mock-success-0001",
  "status": "success | failed | stage_b_required",
  "error": {"taxonomy": "selector_not_found", "message": "...", "job_id": "...", "details": {}, "screenshot": "/path/shot.png"},
  "screenshot": "/path/shot.png",
  "final_url": "https://example.org/thanks",
  "started_at": "2026-11-17T06:00:00+00:00",
  "finished_at": "2026-11-17T06:01:00+00:00"
}
```

## 4. Autonomy stages (binding)

- **Stage A**: defined forms are filled, submitted and verified automatically.
- **Stage B**: captcha gates / unsolvable hurdles / bot detection → abort, report
  `stage_b_required` (taxonomy `captcha_unsolvable` / `bot_detection` map to this
  status). The runner never fights bot detection in a loop.
- **Stage C1 (tabu, always):** banking/payment URLs are rejected during inbound
  validation, even for login jobs.
- **Stage C2 (login, controlled, implemented):** requires `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true`
  and a host matching `PAGE_RUNNER_ALLOWED_HOSTS` (default `["*"]`). Credentials are
  referenced via `auth.credential_ref` and resolved from the encrypted local store on
  the Pi; plaintext never leaves the device, is never logged/reported, and password
  fields are masked in screenshots (`auth.mask_selectors`). Credential usage is
  audit-logged by ref + timestamp only (B-13). Plain HTTP is allowed only for
  loopback/private hosts (home-network device UIs).

## 5. Error taxonomy

| Taxonomy | Meaning | Runner behaviour |
| --- | --- | --- |
| `job_rejected` | schema invalid or stage C | abort, no browser started |
| `selector_not_found` | expected selector missing | abort, screenshot attached |
| `page_structure_changed` | verification of a step failed | abort, screenshot attached |
| `timeout` | navigation/success wait exceeded | one retry, then report `failed` |
| `network_error` | HTTP/navigation failure | retry with backoff, then report `failed` |
| `captcha_unsolvable` | captcha gate not solvable | abort → status `stage_b_required` |
| `bot_detection` | e.g. HTTP 403 wall | abort → status `stage_b_required` |
| `stage_b_required` | user must finish manually | reported as status `stage_b_required` |
| `profile_value_missing` | `value_ref` not in local store | abort, no secret material in the payload |
| `credential_missing` | `credential_ref` not in the encrypted local store | abort before any input, no secret material in the payload |
| `login_failed` | login success signal not observed (bad credentials / captcha gate) | abort with masked screenshot |
| `ref_host_not_allowed` | referenced vault ref is not scoped to the job/goto-step host (B-46) | abort before any browser starts |
| `session_blocked` | login form missing, active-session marker visible (B-56) | abort; wait for device idle timeout or reboot — never retry |
| `already_submitted` | `skip_if_text_visible` matched before submit (B-62 idempotency guard) | abort, no second submit |

Every error payload contains `job_id`, `message`, optional `details` and a
`screenshot` reference when a page was available.

## 6. Security model

- **Outbound-only**: the runner initiates all connections. The only socket it opens is
  the health endpoint, bound to loopback; `PAGE_RUNNER_HEALTH_HOST` is validated at
  startup and refuses non-loopback values.
- **Secrets**: `PAGE_RUNNER_API_KEY` comes from the environment / a `0600` env file
  (`/etc/pagerunner/env`); never in code, jobs, logs or commits. CI tokens are
  read-only (`permissions: contents: read`).
- **Personal data & credentials**: only inside the protected state/profile directories
  (mode `0700`, files `0600`). Jobs contain `value_ref` / `credential_ref` placeholders;
  the credential store is encrypted at rest (Fernet/AES-GCM) with the key next to it
  (`0600`); error details deliberately avoid echoing values (only lengths/refs). B-46: each
vault entry may pin `allowed_hosts`; `enforce_ref_host_scoping` rejects a job whose host (or
goto-step host) is not allowed for a referenced ref — taxonomy `ref_host_not_allowed`, before
any browser starts. Legacy entries without the key are unscoped (`["*"]`).
  TPM2-sealing of the key is planned (backlog B-23). Cloud compromise cannot expose
  credentials: the orchestrator only ever receives the ref names.
- **Stage C**: credential-like `value_ref`s and login/banking/payment URLs are rejected
  in `inbound/validator.py`; plain HTTP is only allowed for localhost.
- **Dependencies**: pinned in `requirements.txt` / `requirements-dev.txt`; CI runs
  ruff, black, mypy and pytest on every PR; pre-commit runs secret scanners.
- **Hardening of the browser session**: persistent profile, normal user agent,
  `navigator.webdriver` neutralized via init script,
  `--disable-blink-features=AutomationControlled`, randomized 0.3–1.5 s pauses,
  human-like mouse movement and scrolling.

## 7. Operations

- systemd unit `deploy/pagerunner.service`: dedicated `pagerunner` user,
  `EnvironmentFile=/etc/pagerunner/env`, `Restart=on-failure`, `KillMode=mixed`
  (cleans up hanging Chromium processes), headful via `xvfb-run -a`.
- Logs: structured JSON to stdout → journald, correlation via `job_id`
  (`logging_config.JsonFormatter`).
- Health: `curl http://127.0.0.1:8080/health` → version, last poll, queue length,
  processed jobs. Verify no public listener with `ss -tlnp`.
- Concurrency: MVP runs one job at a time (`PAGE_RUNNER_MAX_CONCURRENCY=1`).
- Update: `git pull` in `/opt/pagerunner` + `systemctl restart pagerunner`.
- Outbox/state: results pending re-delivery live in `PAGE_RUNNER_OUTBOX_DIR`
  (inspect with `ls`), processed job ids in `PAGE_RUNNER_STATE_DIR/processed.json`;
  both directories are `0700`, files `0600`. Health exposes `outbox_pending`.

## 8. Testing strategy

- Unit: schema validation, stage C rules, error taxonomy, config guards, profile store
  permissions, poller/reporter against `httpx.MockTransport`, health endpoint.
- Integration (`pytest -m integration`): full `run_job` against `mocksite/` served on
  `127.0.0.1` — success path, broken selector (`selector_not_found` + screenshot),
  unsolvable captcha (`stage_b_required`). Auto-skipped without a chromium build.
- CI (`.github/workflows/ci.yml`): ruff, black, mypy, pytest incl. chromium on
  `ubuntu-latest`, coverage gate, gitleaks secret scan, read-only token.

## 9. Documentation map

- `README.md` — what it is, 15-minute quickstart, configuration, service, security checks
- `docs/architecture.md` — this document (living architecture)
- `docs/runbook.md` — host setup + verification checklist (used when the Pi arrives)
- `docs/backlog.md` — prioritized backlog (PO view) and dependency policy
- `docs/orchestrator-api.md` + `docs/cloud-orchestrator.md` — cloud contract and cloud-queue build plan; `tools/` holds the reference mock and the local bridge queue
- `CONTRIBUTING.md` — dev workflow, style, testing and security rules for changes
- `SECURITY.md` — security policy, scope, reporting
- `.github/` — CI, Dependabot, PR/issue templates; `deploy/` — systemd unit; `examples/` — synthetic fixtures

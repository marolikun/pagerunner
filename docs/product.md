# Product — purpose, scope, non-goals

Confirmed scope (product-owner decision). This is the canonical reference; the
architecture details live in [architecture.md](architecture.md).

## Purpose

PageRunner is a personal browser assistant. The user tells Mistral (chat, e-mail,
Slack, …) what should happen on the web; Mistral turns that into a validated job in a
cloud queue. The PageRunner service on the user's Raspberry Pi in the home network polls
that queue (outbound only), executes the job with a real local Chromium, verifies the
outcome, and reports result + screenshot back. The runner itself is deterministic and
needs no LLM at runtime; Mistral is in the loop before and after each job (planning,
visual analysis of screenshots), not during execution.

## Use cases

- Fill and submit defined forms (contact forms, petitions) — autonomy stage A.
- Monitor pages and report changes.
- Log in to sites and act there (home-network device UIs: access point, switch, battery
  storage, Home Assistant; internet sites behind a login) — stage C2, see below. The
  runner acts in the user's name on the user's behalf, using credentials that live only
  on the Pi.

## Autonomy / safety stages (binding)

- **Stage A:** defined forms are filled, submitted and verified automatically.
- **Stage B:** captcha gates / bot detection → abort with `stage_b_required`; the user
  completes that step on their own device.
- **Stage C1 (tabu, hard-blocked):** banking, payments, credit cards — rejected at
  inbound validation, always.
- **Stage C2 (login, controlled — implemented in MVP-2):** opt-in via
  `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` plus a host allowlist (`PAGE_RUNNER_ALLOWED_HOSTS`,
  currently `["*"]`, mechanism ready to restrict). Credentials are referenced by
  `credential_ref` only and stored encrypted on the Pi (Fernet/AES-GCM, key `0600`);
  the cloud never sees plaintext. Password fields are masked in screenshots; credential
  values are never logged or reported (audit log records only the ref + timestamp).

## Active operator decisions (set on the Pi)

- `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` + `PAGE_RUNNER_ALLOWED_HOSTS=*` — deliberate operator
  decision; the C1 guard (banking/payment always rejected) is unaffected and stays hard-active.
- Credentials are captured only directly on the Pi via `pagerunner credentials set <ref>` —
  never via chat, agents or git.
- Deploys on the Pi are pull-based human decisions (`tools/update-pagerunner.sh`, versioned in the repo); no auto-pull.
- The repo stays public-ready: neutral naming, no personal data in history.

## Non-goals

- No mass operation / scraping, no public reachability, no inbound ports, no LLM at
  runtime, no banking/payment automation.

## Data flow

```
user → Mistral (chat/e-mail/Slack) → job JSON in cloud queue
  → Pi polls outbound (bearer auth) → validate (schema + policy) → execute in local
  Chromium (persistent profile, human-like timing) → verify → screenshot
  → result JSON + screenshot outbound POST → Mistral
Fail-safe: unreportable results are spooled in the local outbox and retried; completed
job_ids are deduplicated (idempotent).
```

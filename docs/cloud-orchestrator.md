# Mistral cloud orchestrator — blueprint (B-28)

The Pi side is frozen (see [orchestrator-api.md](orchestrator-api.md)); this document is
the build plan for the cloud side, which turns chat/e-mail/Slack/scheduled intents into
schema-conformant jobs and persists results. The Pi stays outbound-only: job intake is
always via the poll channel, never via an inbound port on the Pi.

## Must-have requirements (derived from the frozen contract)

1. Exactly two endpoints per [orchestrator-api.md](orchestrator-api.md):
   `GET {base}/jobs/next` (Bearer `PAGE_RUNNER_API_KEY`, `204` = empty, `200` + job JSON;
   **consuming** — one GET serves the job once, FIFO) and
   `POST {base}/results` (multipart: `result` JSON + optional `screenshot` PNG; `2xx` = ack).
2. Persistent job queue with claim semantics. The runner additionally dedupes terminal
   results client-side by `job_id`, so an accidental re-serve is harmless but must not
   happen in normal operation.
3. HTTPS only in production. No other auth scheme towards the Pi.
4. Result persistence (JSON + screenshot) as the cloud-side evidence store, addressable
   by `job_id` + timestamp.
5. Phase-2 intake channels: chat / webhook / Slack enqueue schema-conformant job JSON
   (validate against `contracts/job.schema.json` before enqueueing; reject with a clear
   error otherwise). Simple queue management (list, delete; prioritization later).
6. No cloud→Pi access of any kind: the Pi health endpoint is strictly `127.0.0.1:8080`.
   Pi state visible in the cloud only via runner-originated traffic (result payload /
   periodic status), never by pulling from the Pi.

## Architecture options (decision: Markus + Vibe, criteria below)

- **Option A — Mistral Workflow/App (AI Studio):** no own infra, scheduler built in,
  native connectors for Slack etc. (good for phase 2). Open question: persistent
  multi-job queue semantics and multipart handling inside the workflow model.
- **Option B — small standalone HTTPS service** (any hoster): full control over queue
  persistence (file/DB) and multipart; classic deployment, more operating load.

Decision criteria: unattended 24/7 operation without separate ops effort, phase-2
connector integration, and clean multipart support (the only suspected stumbling block
of option A).

## Decision record — 2026-11-21, decider: operator (Markus)

**Chosen: Option A — Mistral Workflow/App (AI Studio).**

Rationale: no own server/ops effort, scheduler built in, and phase-2 intake channels
(chat / Slack / e-mail → job JSON) come via native Mistral connectors. Single vendor
(Mistral) for dispatcher + intake.

Binding conditions before the Pi is switched over:

1. The frozen contract ([orchestrator-api.md](orchestrator-api.md)) is unchanged and is
   the **acceptance test**: `GET {base}/jobs/next` must be consuming (one GET = one job,
   FIFO order) and `POST {base}/results` must accept `multipart/form-data` (`result` JSON
   + optional `screenshot` PNG) and answer `2xx`.
2. The known open risk of option A — persistent FIFO queue semantics and multipart
   handling inside the Workflow model — becomes a **must-verify item**: run
   `tests/test_orchestrator_contract.py` against a staging endpoint of the Workflow, using
   `docs/contracts/*.schema.json` and `tools/mock_orchestrator.py` as the reference.
3. If that verification fails, fall back to **Option B** (recommended: Cloudflare
   Workers + D1, free tier covers our volume; classic alternative: Hetzner CX23
   ~€5.49/mo). The frozen contract makes the switch a 3-env-var change on the Pi.
4. Pi switch procedure (unchanged): set `PAGE_RUNNER_JOB_ENDPOINT`,
   `PAGE_RUNNER_RESULT_ENDPOINT`, `PAGE_RUNNER_API_KEY` to the https URLs,
   `systemctl restart pagerunner`, then verify via health (`jobs_processed`,
   `outbox_pending`, `last_poll`) and one smoke job end-to-end.

## Implementation guide — Mistral App on AI Studio (Option A, decided 2026-11-21)

The queue is a small Mistral App (FastAPI module + managed Postgres) deployed from a Git
repository you control. Endpoints mount under `/api`, so the Pi's base URL is
`<public-app-url>/api` and the contract paths are `/api/jobs/next` + `/api/results`.

0. **Prereqs:** `mistral` CLI (v0.18+; else `curl -fsSL https://mistral.ai/cli/install.sh | MISTRAL_NO_MODIFY_PATH=1 MISTRAL_INSTALL_BUN=1 bash`, then add `~/.mistral/bin` to `PATH`), Docker running (local Postgres), and **`mistral login` in a browser (one-time, your action)**; then `mistral context set` to org `Markus` / workspace `Default Workspace` (IDs from the MCP `whoami`).
1. **Repo:** `marolikun/pagerunner-orchestrator` (created by the operator 2026-11-21, private) — clone it, work inside it. The app is already scaffolded and implements the contract (see its README).
2. **Scaffold:** `mistral init . --caps fastapi,postgres,apps -y` (core is automatic; no frontend/worker needed for phase 1).
3. **Routers** (directory tree = URL tree under `apps/api/src/api/routers/`, mounted at `/api`):
   - `api/runner/__init__.py`: declare the access group with a Bearer dependency — read the key from the secret/env (`ORCH_API_KEY`), compare with `secrets.compare_digest`, else `401`. Never hardcode it.
   - `api/runner/jobs/next.py`: `GET /api/jobs/next` — transactional claim from the Postgres `jobs` table (`UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED) RETURNING payload`) → `200` + job JSON or `204`. One GET = one consumption, FIFO by `created_at`.
   - `api/runner/results.py`: `POST /api/results` — `await request.form()`, validate the `result` field against the contract schema (`docs/contracts/result.schema.json`, copied into the app), store row in `results` (+ screenshot in `result_screenshots` or object storage later) → `201`; invalid → `422`.
   - DB tables go into the `packages/py/db` package (Alembic models/migrations).
4. **Secrets (verified wiring, 2026-11-21):** the app's `env` package resolves the field
   `orch_api_key` (marked `WorkspaceSecret`) from the **workspace secret `ORCH_API_KEY`**
   (Secrets Manager name, lowercased `orch_api_key`) at process start — but only when the
   app's environment has `MISTRAL_SECRETS_ENABLED=true` **and** `MISTRAL_API_KEY` set.
   So in Studio → app `pagerunner-orchestrator` → module `api`:
   - **Secrets tab:** only `MISTRAL_API_KEY` = a workspace API key with secrets read access.
     Do **NOT** set `ORCH_API_KEY` there — a plain env/secret value would override the
     workspace-secret resolution and the Pi's Bearer key would 401.
   - **Environment:** `MISTRAL_SECRETS_ENABLED=true`.
   - Then **restart the module** (secret/env changes do not auto-restart; without a restart
     `orch_api_key` stays unset and every request 401s).
   - **Known bug, fixed by patch:** the `env` package's workspace-secret reader did not accept
     the live Secrets API response shapes (values answered as `{"items": [...]}` with prefixed
     names), so `orch_api_key` silently stayed `None` and every runner request returned 401.
     Fix: `tools/patches/orchestrator-env-secrets-fix.patch` (applied to
     `marolikun/pagerunner-orchestrator`, includes regression tests). Deploy an orchestrator
     commit that includes this patch before switching the Pi.
   - Workspace → Secrets Manager: secret `ORCH_API_KEY` holds the actual random Bearer value
     (verified present, 64 chars). `tools/pi-cloud-switch.sh` on the Pi fetches exactly this
     value via `GET /v1/secrets/values?names=secret:workspace:orch_api_key`, so app and Pi
     always share the same key. Locally (dev) the value comes from `.env` (gitignored;
     only placeholders in `.env.example`).
5. **Local test:** `mistral dev --no-open --filter server` (starts FastAPI + Postgres via Docker), then from this repo: `python tools/contract_check.py --base-url http://localhost:3000/api --api-key <dev-key>` — must print `CONTRACT CHECK PASSED` (auth-401, poll-204/consuming-get, job-schema, result-2xx). `tools/contract_check.py` is the reusable acceptance harness for staging and production.
6. **Deploy:** commit + push to `origin` (deploy builds the pushed commit), then `mistral deploy --organization <org-id> --workspace <ws-id> --json`;
   **Redeploy checklist (learned from the 2026-11-28 regression, B-58):** a module redeploy must keep ALL patches under `tools/patches/` applied — especially `orchestrator-result-readback.patch` **and** `orchestrator-result-readback-chunked.patch` (base64 + `part`/`part_size` readback of `GET /api/intake/results/{job_id}`; without them `get_pagerunner_result` returns no `screenshot_base64` and chat image output is dead). After every deploy: re-import `docs/orchestrator-intake.openapi.json` into the Studio connector and probe one job end-to-end incl. readback with `part=0`. follow the run to success via the MCP tools (`list_app_deploy_runs`, `get_app_deploy_run`, then `list_apps`/`get_app` for the production URL and module IDs). Runtime logs: `get_app_logs`. **Correction 2026-11-29 (B-58 resolved):** the readback patches are long part of the repo history at `e41f4e8` (`8763620`, `733a4fc`, `c2da118`) — the 2026-11-28 failure was a stale running instance despite the matching version label; a fresh CLI redeploy of the same commit restored `screenshot_base64` + part-chunking (probe job `b58-probe-0001`, 2026-11-29). So after every deploy, don't trust the version label alone: always run one probe job and read back with `part=0&part_size=800`. Note: the connector gateway truncates tool responses at ~2.4 KB and `screenshot_base64` is the last (largest) JSON field, so it is cut first — default `part_size=3500` or whole-image readback arrives truncated in chat (`truncated:true`); only chunks with `part_size<=~1500` arrive intact (`truncated:false`, verified 2026-11-29 via gateway probe on `b58-probe-0001`). Also apply `orchestrator-result-readback-chat-defaults.patch` (after the two readback patches) so the server defaults are chat-safe (`part=0`, `part_size=800`) — then a plain `screenshot=true` readback returns the first chunk intact over the connector; the whole image is only available via explicit `part=-1` (raw API).
7. **Acceptance before touching the Pi:** `python tools/contract_check.py --base-url https://<app-url>/api --api-key $ORCH_API_KEY` must be all PASS — this is the must-verify item from the decision record (consuming GET + multipart inside the platform). Only then switch the Pi's three env vars (`PAGE_RUNNER_JOB_ENDPOINT`, `PAGE_RUNNER_RESULT_ENDPOINT`, `PAGE_RUNNER_API_KEY`) and `systemctl restart pagerunner`; verify via health + one smoke job.
8. **Phase 2 intake (chat/Vibe, done):** `POST /api/intake/jobs` (operation_id
   `enqueue_pagerunner_job`, gateway-auth only, C1 rejected at intake) + Studio HTTP
   connector importing `docs/orchestrator-intake.openapi.json` → MCP tool
   `enqueue_pagerunner_job` in Le Chat/Vibe. Patch:
   `tools/patches/orchestrator-intake-connector.patch`; click-through:
   `docs/studio-connector-setup.md`. Remaining: Slack/e-mail → webhook triggers
   (`create_trigger` MCP tools) hitting the same intake route.
   **Live-Validierung 2027-01-01 (Vibe-Session):** Screenshot-Job `youtube.com` lief
   produktiv durch die ganze Kette (Chat → Connector → Cloud-Queue → Pi → Readback):
   24 s Laufzeit, Consent-Overlay automatisch via `accept_cookies`, `final_url` korrekt,
   Readback 8 Chunks à 1500 sauber zusammensetzbar — erster Real-World-Beweis am
   „schwierigen" Ziel (bisher nur example.com).
   **B-45 job history (Spec done, PR #125):** `GET /api/intake/jobs` (operation_id
   `list_pagerunner_jobs`, query `limit` default 20/max 100, optional `status` filter) →
   array of job summaries newest-first (job_id, type, status, error_taxonomy/message,
   final_url, started/finished_at, has_screenshot, screenshot_parts) — metadata only, no
   screenshot bytes, gateway-safe. Orchestrator-Implementierung als Patch
   `tools/patches/orchestrator-job-list.patch` (GET-Handler `list_pagerunner_jobs` in
   `apps/api/src/api/routers/api/intake/jobs.py` + `list_recent()` in
   `packages/py/db/src/db/accessors/result.py`; gegen den echten bf68a89-Stand gebaut,
   Fixture-getestet), dann Studio-Connector re-importieren → neues MCP-Tool
   `list_pagerunner_jobs` im Chat. Deploy-Ablauf wie gehabt: Patch im Orchestrator-Clone
   `git apply --check` → apply → commit → push → `mistral apps deploy --yes --json`.

## Follow-up order after the cloud queue exists

1. Local orchestrator in repo (bridge, `tools/local_orchestrator.py`) — done, see runbook.
2. Minimal cloud queue (queue + results only, no intake UI); switch on the Pi via the
   three env vars (`PAGE_RUNNER_JOB_ENDPOINT`, `PAGE_RUNNER_RESULT_ENDPOINT`,
   `PAGE_RUNNER_API_KEY`) → `systemctl restart pagerunner`.
3. Intake channels — phase 2: chat/Vibe via Studio HTTP connector (done, see §8);
   Slack/e-mail via webhook triggers still open.
4. B-12 watchdog timeout (backlog).
5. Credential workflow only when a real login-job use case exists (credentials are only
   ever captured on the Pi via `pagerunner credentials set`).

## Operator decisions to respect (unchanged)

- `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` + `PAGE_RUNNER_ALLOWED_HOSTS=*` is an active,
  deliberate operator decision; the C1 guard (banking/payment always rejected) stays
  hard-active and must not be weakened — also not cloud-side.
- Credentials are only ever captured directly on the Pi, never via chats, agents or git.
- Repo stays public-ready: neutral naming, no personal data in commits.

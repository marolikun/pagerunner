# Orchestrator API contract (v1)

The Mistral cloud exposes exactly **two endpoints** that the Pi consumes — always
outbound, never inbound. The schemas are generated from the runner's pydantic models
and are the single source of truth:

- [contracts/job.schema.json](contracts/job.schema.json) — a job the queue returns
- [contracts/result.schema.json](contracts/result.schema.json) — a result the runner posts

Reference implementation for local/CI testing: `tools/mock_orchestrator.py`.

## Authentication

Every request carries the contract key (`$PAGE_RUNNER_API_KEY`) in **two** headers:
`Authorization: Bearer <key>` and `X-PageRunner-Key: <key>`. Orchestrators accept either.
The dual header exists because the **Mistral Apps gateway strips `Authorization` and
`X-Api-Key`** before proxying to the module (verified 2026-11-21 via a header dump at the
module) but forwards custom `X-*` headers — so behind that gateway the contract key
arrives via `X-PageRunner-Key`.
When the orchestrator is a **Mistral App**, the platform gateway additionally requires a
Mistral workspace API key as `X-Api-Key` (machine-to-machine caller auth) — the runner
sends it as `PAGE_RUNNER_GATEWAY_API_KEY`. Local bridges/mocks ignore `X-Api-Key`.
`401`/`403` mean a configuration error on one of the two sides (the runner surfaces
them as `network_error` with backoff — check the keys and endpoint host).

## `POST {base}/jobs` — enqueue a job (intake side, e.g. chat/Slack later)

Intake envelope — the **full job goes into `payload`**; top-level fields beyond the
envelope are ignored by the orchestrator:

```json
{
  "job_id": "mock-success-0002",
  "type": "form_submit",
  "url": "http://127.0.0.1:8765/index.html",
  "payload": { "...": "the complete job object, must validate against job.schema.json" }
}
```

- `201` + `{"queued": "<job_id>"}`; `409` when the `job_id` is still queued.
- `payload.job_id` must equal the envelope `job_id` (422 otherwise).
- The queue hands the **payload** to runners via `GET /jobs/next`.
- Helper: `tools/enqueue_job.py --job <file> [--job-id <fresh-id>]` reads keys from
  `/etc/pagerunner/env` and sends the correct envelope. Use a fresh `job_id` for retries —
  the runner dedupes terminal results by `job_id` and skips re-delivered ones.

## `POST {base}/intake/jobs` — enqueue from chat/agents (Studio HTTP connector)

Intake variant for chat/Vibe/workflows, authenticated by the **Apps gateway only**
(workspace credential as `X-Api-Key`) — the contract key is NOT required here, so chat users
can enqueue without ever seeing `ORCH_API_KEY`. Same envelope as `POST {base}/jobs`:

```json
{
  "job_id": "chat-0001",
  "type": "form_submit",
  "url": "https://example.com/form",
  "payload": { "...": "complete job object, must validate against job.schema.json" }
}
```

- `201 {"queued": "<job_id>"}`; `409` job_id still queued; `422` on `payload.job_id` mismatch
  or stage C1 (banking/payment URL — rejected at intake, mirroring the runner-side guard).
- `operation_id="enqueue_pagerunner_job"` — Studio HTTP connectors import the OpenAPI spec
  (`docs/orchestrator-intake.openapi.json`) and expose exactly this operation as the MCP tool
  `enqueue_pagerunner_job`. See `docs/studio-connector-setup.md`.

## `GET {base}/intake/results/{job_id}` — read back a stored result (chat/agent side)

Same gateway-only auth as the intake route. Returns the newest stored result for the job:

```json
{
  "result": { "job_id": "chat-0001", "status": "success", "final_url": "...", "...": "..." },
  "screenshot_base64": "iVBORw0KG...",
  "screenshot_content_type": "image/png"
}
```

- `200` with the result (screenshot fields present only when one was posted);
  `404` when no result is stored for the `job_id` yet (job still queued/running).
- **Long-poll (B-39):** optional query param `wait_s` (seconds, default `0` = immediate 404).
  With `wait_s > 0` the request waits server-side (results re-checked every 0.5 s) and answers
  `200` as soon as a result is stored, else `404` after the wait. Per-request cap:
  `INTAKE_WAIT_S_MAX` (default `10` — measured live 2026-11-27: the connector gateway cuts
  held requests at roughly 15–20 s, while `wait_s=10` reliably holds and returns, so keep the
  cap at or below 10); server-side default when `wait_s` is omitted:
  `INTAKE_DEFAULT_WAIT_S` (default `0`). Use one call with a moderate `wait_s` instead of
  tight polling loops — fast poll bursts make the connector gateway answer
  HTTP 429 "rate limit exceeded" (60 s window); see the polling rule in
  [webhook-intake.md](webhook-intake.md).
- **Chunked screenshot readback (B-58):** `part`/`part_size` query params (chat-safe defaults
  `part=0`, `part_size=800` via `orchestrator-result-readback-chat-defaults.patch`; connector
  gateway truncates responses at ~2.4 KB, so `part_size<=~1500` arrives intact).
  ⚠️ **`part=-1` (whole image) is only honored on the raw API** — in the chat/connector
  context it is **silently rewritten to `part=0`** (live 2027-01-01: no error, no warning).
  Always check `total_parts` and fetch `part=0..total_parts-1`, or use the raw API for the
  whole image. (Backlog B-71: warning-in-response requested.)
- **Latency expectation (live 2027-01-01, screenshot-class job e.g. youtube.com):** execution
  ~24 s; readback answers `404` for ~15–30 s after job end until the result is stored — use
  `wait_s=10` long-poll; total enqueue → readable result ≈ 45–60 s.
- `operation_id="get_pagerunner_result"` → MCP tool `get_pagerunner_result` in the Studio
  connector (patch `tools/patches/orchestrator-result-readback.patch`).
- The runner-facing `POST {base}/jobs` keeps contract-key auth and is `include_in_schema=False`,
  so it never leaks into the connector spec.
- Phase 3 (Slack/e-mail → job): Studio trigger → agent with the PiPageRunner connector → same
  intake route; see [webhook-intake.md](webhook-intake.md). Intake stays gateway-auth-only and
  keeps the server-side C1 (banking/payment) rejection.

Job types (`type` field, see `contracts/job.schema.json`): `form_submit` (fields + submit +
success signal; optional `auth` login block under stage C2) and `screenshot` (navigate to `url`,
capture a screenshot — no form steps, no success signal, no auth). Both accept cookie banners
automatically by default (`accept_cookies=true`): if no explicit `cookie_banner_selector` is set,
a built-in accept-all selector list (common CMPs + German/English accept-all texts +
paywall overlays like „Weiter mit Werbung“ / „Continue with ads“) is tried across all frames,
best-effort. On the runner this list is extensible: the repo-shipped
`data/overlay_selectors.txt` plus a learned file on the Pi
(`PAGE_RUNNER_LEARNED_SELECTORS_FILE`, default `<state_dir>/learned_overlay_selectors.txt`)
are merged in, and every successfully clicked overlay selector is appended there
(self-learning; see `docs/runbook.md`). An explicit `cookie_banner_selector` always wins and
is learned too after a successful click. Screenshot jobs also wait briefly for network
idle after accepting, and support `full_page=false` + `image_format="jpeg"`/`image_quality`
for small evidence payloads; `viewport_width`/`viewport_height` shrink the browser window
(→ much smaller screenshots). Example: `examples/job_screenshot.json`.

## `GET {base}/jobs/next` — fetch next job

- `204 No Content` → queue empty (runner polls again after `PAGE_RUNNER_POLL_INTERVAL_S`, default 5 s).
- `200 OK` + Job JSON object (must validate against `job.schema.json`).
- The runner answers immediately; no long-polling required. Client timeout 15 s.
- `job_id` must be unique per task. Redelivery is safe (the runner dedupes terminal
  results by `job_id`), but the queue should deliver each job once.
- The runner validates every job before executing: schema + policy (stage C1
  banking/payment always rejected; stage C2 login requires
  `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` and a host in `PAGE_RUNNER_ALLOWED_HOSTS`;
  plain `http` only for loopback/private hosts). Rejected jobs come back as a result
  with `error.taxonomy = "job_rejected"` — treat that as terminal for the job.

## `POST {base}/results` — report a result

- `Content-Type: multipart/form-data`
  - form field `result`: Result JSON (must validate against `result.schema.json`)
  - optional file field `screenshot`: `image/png` evidence
- `2xx` → ack; the runner removes the entry from its local outbox.
- non-`2xx` → treated as transient: the runner spools the result into
  `PAGE_RUNNER_OUTBOX_DIR` and retries on the next poll cycle and at startup
  (at-least-once delivery; dedupe by `job_id` on the orchestrator side).
- Client timeout 30 s.

## TLS / network posture

Production endpoints must be `https`. The runner itself opens no inbound ports;
its only listener is the health endpoint on loopback (`127.0.0.1:8080`).

## Wiring on the Pi

```bash
# /etc/pagerunner/env
PAGE_RUNNER_JOB_ENDPOINT=https://<orchestrator-host>/jobs/next
PAGE_RUNNER_RESULT_ENDPOINT=https://<orchestrator-host>/results
PAGE_RUNNER_API_KEY=<secret>
```

Verify with the health endpoint: `curl -s http://127.0.0.1:8080/health` exposes
`jobs_processed`, `outbox_pending`, `last_poll`. See [runbook.md](runbook.md) §8.

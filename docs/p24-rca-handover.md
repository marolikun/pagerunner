# P-24 RCA-Handover an das PiOps-Projekt (2026-12-11)

Ziel: PiOps (Host-Agent auf derselben Pi, Repo `marolikun/piops`) soll bei der Frage helfen,
warum die PiOps-Queue-Routen am Orchestrator **am Apps-Gateway** geblockt werden. Dieses Dokument
ist self-contained und kopierfertig.

## 1. Kontext

- **PageRunner** (`marolikun/pagerunner`, public): outbound-only Browser-Runner auf der Pi.
  Jobs: Chat → Studio-Connector → Orchestrator-App → Queue → Pi → Result zurück.
- **Orchestrator** (`marolikun/pagerunner-orchestrator`, privat): Mistral-Studio-App
  (`01a1fb6b-9a5d-7512-967e-30a2dcb4a048`), Workspace `860ea90f-…`, URL
  `https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run`,
  Modul `api` (FastAPI/uvicorn), Postgres-Modul. Deploy per `mistral` CLI v0.23.0 aus lokalem
  Clone auf der Pi (`mistral apps deploy --yes --json`; baut nur **gepushte** Commits).
- **P-24**: PiOps soll Jobs aus derselben Orchestrator-App ziehen können:
  `GET /api/piops/jobs/next` (204/200) + `POST /api/piops/results` (201), Auth per
  `X-PiOps-Key` **und** `Authorization: Bearer` (Gateway streift `Authorization`).

## 2. Was gebaut wurde (alles in pagerunner gespiegelt, PRs #166–#169 gemerged)

- Patch `tools/patches/orchestrator-piops-routes.patch` (6 Dateien: piops-Router
  `_init_.py`/`jobs/next.py`/`results.py`, `claim_next_exec()` im DB-Accessor, Env-Feld
  `piops_api_key`) + Fixtures + Apply-/Contract-Tests.
- Orchestrator-Commits: `07050ea` (Patch), `6701155` (.mistral gitignore), `2844385`
  (Routen schema-sichtbar — `include_in_schema=False` entfernt), `aa80f7f` (mistral.json
  routes um `/api/piops/jobs/next` + `/api/piops/results` ergänzt).
- Tools auf der Pi: `tools/piops_secret_diag.py` (Secret-Vergleich per SHA256, nie Klartext),
  `tools/piops-e2e-check.sh` (Secret-Match + Smoke 204/401/401 + piops-Log + Crosscheck).
- Pi: `/etc/piops/env` (`PIOPS_API_KEY` + Endpoints), Studio-Workspace-Secret `piops_api_key`,
  Modul `api` Env-Eintrag `PIOPS_API_KEY`.

## 3. Symptom-Timeline & RCA-Ergebnisse (jede Aussage live verifiziert)

1. **Deploy ging nur mit gepushtem Commit**: CLI v0.23.0 verweigert lokale Commits
   („Only a pushed commit can be built“, exitCode 7) und verlangt saubereren Tree
   (CLI verschiebt `.mistral/cache` → `.mistral/snapshots` = 2 uncommitted changes → Fail).
   Pi-SSH-Keys sind read-only → Push via HTTPS + fine-grained PAT (nur dieses Repo, Contents write)
   + `git config url."https://github.com/".insteadOf "git@github-orch:"`.
2. **Workspace-Secret war immer heil**: `piops_secret_diag.py` → `VERDICT: MATCH`
   (Hash `ed0be1d98c3048f8` = Pi-`PIOPS_API_KEY`; `orch_api_key` = `1846a889d59e54ad` = Pi-`PAGE_RUNNER_API_KEY`).
   Secret-Namen werden **kleingeschrieben** normalisiert (`secret:workspace:piops_api_key`),
   Werte sind **write-only** (nur per Hash vergleichbar).
3. **Intake-401 (~23:23) war ein Studio-Modul-Env-Problem, kein Secret-Problem**: nach einem
   Edit am Modul-`api`-Secrets-Tab löste das Modul keine Workspace-Secrets mehr
   (`orch_api_key=None` → jede Request 401, Modul-Log zeigt 401 auf `/api/jobs/next`).
   Fix: `MISTRAL_SECRETS_ENABLED=true` wieder setzen → Intake wieder 204. **Lesson:** Deploys
   fassen Modul-Env/Secrets nie an („left alone“); Secrets-Tab-Edits können die Liste ersetzen.
4. **Das eigentliche P-24-Problem — Gateway-Allowlist**: `/api/piops/*` antwortet
   `401 {"error":"session_expired"}` (Gateway-eigene Session-Auth, nicht das Modul!) und
   taucht **nie** im Modul-Access-Log auf. Zum Vergleich: `/api/jobs/next`, `/api/results`,
   `/api/intake/*` werden durchgeleitet (erscheinen im Modul-Log); `/api/xyz`, `/api/health`,
   `/openapi.json` werden ebenso geblockt. Selbst mit deploystem Commit `aa80f7f`
   (Routen schema-sichtbar + explizite `mistral.json`-Routen) bleibt `/api/piops/*` geblockt.
   ⇒ Die öffentliche Gateway-Allowlist folgt weder dem Live-OpenAPI-Schema noch
   `mistral.json`-Routen pro Deploy (ggf. beim App-Anlegen gecacht oder app-level in Studio gepflegt).
5. **Gateway-Header-Regel** (bereits 2026-11-21 verifiziert, gilt weiter): `Authorization`/`X-Api-Key`
   werden vor dem Modul gestrippt; Custom-`X-*`-Header gehen durch ⇒ Dual-Header-Auth nötig.
6. **Modul-Restart nach Secret/Env-Änderung nötig** (kein Auto-Restart; Redeploy via CLI reicht).

## 4. Aktueller Stand (verifiziert 2026-12-11)

- **Rollback durchgeführt**: Orchestrator-main `dda8329` (Reverts von `aa80f7f`, `2844385`,
  `6701155`, `07050ea` + `.mistral`-Chore), Studio-Secret `piops_api_key` gelöscht,
  `PIOPS_API_KEY` aus Modul `api` entfernt, `/etc/piops/env` bereinigt, piops restartet.
- `/api/piops/*` → wieder `401 session_expired` (wie vor P-24). Intake/ORCH heil (204-Polls,
  Health `ok`, `outbox_pending: 0`).
- **Ursprungsfunktion bewiesen**: Job aus dem Chat enqueued (201) → Pi claimt (200) →
  `https://example.com` im Browser → Result + Screenshot in der Queue (Readback 200).
- P-24 im Backlog: `docs/backlog.md` → Sektion „Cross-Project: PiOps-Koordination (P-xx)“,
  Status `parked`, Flag „⚠ ACHTUNG, KOMPLIZIERT“. Vollständige RCA + Rollback:
  `docs/p24-rollback-rca.md`. Übergabe-Brief: `docs/piops-integration.md`.

## 5. Konkrete Fragen an PiOps / an wer die Studio-Plattform kennt

1. Wie wird die **öffentliche Routen-Allowlist** eines Mistral-Apps-Moduls gesetzt?
   (App-Level „Routes/Endpoints“ in der Studio-UI? `mistral.json` `routes` mit welcher Syntax —
   Prefix, Wildcard, exakt? Wird sie pro Deploy aktualisiert oder nur beim App-Anlegen?)
2. Warum antwortet das Gateway für nicht freigegebene Pfade `401 session_expired` statt 404 —
   und wie macht man einen Pfad ohne Session öffentlich (der Pi hat nur den `X-PiOps-Key`, keine Session)?
3. Alternative: Sollen PiOps-Jobs statt über die direkte App-URL über den **Studio-HTTP-Connector**
   laufen (Connector-Pfade ohne `/api`, z. B. `/piops/jobs/next`)? Wie werden Connector-Pfade
   auf App-Pfade gemappt, und wäre das der saubere Weg?
4. Gibt es Doku/Erfahrung zu `MISTRAL_SECRETS_ENABLED` + Workspace-Secrets bei **neu angelegten**
   Secrets (Auto-Resolution ohne Modul-Binding — bei uns war `orch_api_key` von Anfang an da,
   `piops_api_key` neu; nach Modul-Env-Edit fiel die Resolution komplett aus).

## 6. Was wir von PiOps-Seite brauchen

- Antwort auf die Fragen aus §5 (oder Pointer auf Doku/interne Kontakte).
- Ggf. ein kurzes Review des PiOps-seitigen Queue-Clients (Poll `wait_s`-Cap 10 s, `POST results`
  als form field `result=<JSON>`, Approvals über `jobs/next`) gegen den Contract in
  `docs/piops-integration.md`.

## 7. Artefakte (alle in `marolikun/pagerunner`, main)

- Patch + Fixtures + Tests: `tools/patches/orchestrator-piops-routes.patch`, `tests/test_orchestrator_patches.py`
- Tools: `tools/piops_secret_diag.py`, `tools/piops-e2e-check.sh` (+ Tests)
- Doku: `docs/p24-rollback-rca.md`, `docs/p24-rca-handover.md` (dieses), `docs/piops-integration.md`, Backlog-Eintrag P-24
- PRs #166–#172 (gemerged)

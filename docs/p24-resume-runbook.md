# P-24 Resume-Runbook (Wiederaufnahme nach Rollback, Stand 2026-12-11)

Voraussetzungen: Rollback-Zustand verifiziert (Orchestrator-main `dda8329`, Secret gelöscht,
`/etc/piops/env` ohne `PIOPS_*`, piops restartet, PageRunner-Ursprung heil — Job `chat-demo-0001`).
RCA: [p24-rollback-rca.md](p24-rollback-rca.md). PiOps-Antwort (Allowlist-Mechanismus):
[PIOPS-HANDOVER.md](PIOPS-HANDOVER.md).

## Was die P-24-Komponente tun soll (Vertrag, gespiegelt aus piops)

- Orchestrator stellt **dedizierte Queue-Pfade** bereit: `GET /api/piops/jobs/next`
  (204 leer | 200 Job-JSON, `?wait_s=` Long-Poll gedeckelt auf 10 s, ein GET = ein Job,
  Claim via `claim_next_piops()` — **type `exec` ODER `approval`**, atomar über
  `UPDATE … WHERE claimed_at IS NULL` auf der gemeinsamen `jobs`-Tabelle; PiOps-Antwort
  Issue #175 vom 2026-12-11) und `POST /api/piops/results` (201 Ack, Form-Feld
  `result=<JSON>`; Chunking P-26 läuft innerhalb des JSON, Server speichert unverändert).
- Auth: `X-PiOps-Key` (Gateway streift `Authorization`, Custom-`X-*` gehen durch;
  Dual-Header wie B-31). Key als WorkspaceSecret `piops_api_key` (Code-Binding
  `env/orchestrator.py: piops_api_key` mit `WorkspaceSecret()`, nie Klartext im Modul-Tab).
- Pi-Seite: nur `PIOPS_JOB_ENDPOINT`/`PIOPS_RESULT_ENDPOINT`/`PIOPS_API_KEY` in
  `/etc/piops/env` (0640 root) — piops pollt die App-URL direkt durchs Gateway.
- Scope P-24 = Queue-Routen **nur** (P-28 Studio-Connector und P-26 Result-Chunking später).

## RCA-Recap (Lessons learned, live verifiziert)

1. Secrets waren nie das Problem (`piops_secret_diag.py` → `VERDICT: MATCH`, Hash-only).
2. **Blocker = Apps-Gateway-Allowlist**: `/api/piops/*` → `401 session_expired`, Request
   erreicht das Modul nie (Modul-Log leer). Weder Live-Schema noch `mistral.json`-Routen
   ändern daran pro Deploy. PiOps-Antwort: Allowlist ist **app-/connector-seitig** —
   `/api/intake/*` läuft im selben Modul session-free → `/api/piops/*` **genauso registrieren**.
3. Gateway streift `Authorization`/`X-Api-Key`, lässt Custom-`X-*` durch.
4. `mistral` CLI v0.23 baut nur **gepushte** Commits + sauberer Tree (`.mistral/` ignorieren).
5. Deploys fassen Modul-Env/Secrets nicht an („left alone") — nach Studio-Änderungen
   Modul-Restart nötig. **Nie Secrets-Tab nach Deploy anfassen**; neue Secrets als
   WorkspaceSecret-Binding im Code + Redeploy. `MISTRAL_SECRETS_ENABLED=true` muss bleiben.
6. Secret-Namen werden kleingeschrieben (`secret:workspace:piops_api_key`), Werte write-only.

## Resume-Schritte (in dieser Reihenfolge)

0. **Studio-Allowlist (Markus, UI):** `/api/piops/jobs/next` + `/api/piops/results` an
   derselben Stelle registrieren wie `/api/intake/*` (app-/connector-seitige Liste).
1. **Pi-Key re-anlegen:** neues 64-hex-Key auf der Pi in `/etc/piops/env` (`PIOPS_API_KEY=…`,
   via `sudo sed -i`, 0640) + Studio-Workspace-Secret `piops_api_key` mit gleichem Wert
   (Secrets Manager). Prüfen: `sudo grep '^PIOPS_API_KEY=' /etc/piops/env | python3 /opt/pagerunner/tools/piops_secret_diag.py --pi-env -` → `VERDICT: MATCH`.
2. **Patch re-apply + Push + Deploy** (auf der Pi):
   ```
   cd ~/pagerunner-orchestrator
   git apply /opt/pagerunner/tools/patches/orchestrator-piops-routes.patch
   git add -A && git commit -m "P-24 resume: piops routes (allowlist-seitig freigegeben)"
   GIT_TERMINAL_PROMPT=1 git push origin main   # Username x-access-token, PAT am Prompt
   mistral apps deploy --yes --json | tail -3
   ```
3. **Smoke:** `sudo -v; bash /opt/pagerunner/tools/piops-e2e-check.sh` → erwartet
   `VERDICT: MATCH`, Smoke `204/401/401`, piops-Log ohne 401 seit Restart, `CROSSCHECK PASSED`.
4. **Outbox:** piops-Outbox leert sich automatisch, sobald die 401 weg ist.
5. **Rollback:** Tabelle in [p24-rollback-rca.md](p24-rollback-rca.md) (Revert + Deploy +
   Secret löschen + `/etc/piops/env` bereinigen + restart).

## Abstimmungsfragen an PiOps — beantwortet 2026-12-11 (Issue #175 / `FOR-PAGERUNNER.md`, piops main `f254bad`+)

1. **Approval-Jobs:** JA, kommen über `jobs/next` → Claim liefert `type IN (exec, approval)`.
   Patch entsprechend geändert (`claim_next_piops`, `LIKE :m_exec OR :m_approval`).
2. **Result-Encoding:** Form-Feld `result=<JSON>` korrekt (gefrorener Contract P-30);
   Chunking (P-26) innerhalb des JSON (`part`/`part_size=800`/`total_parts`), jeder Chunk
   eigener POST, kein multipart. Server speichert unverändert (Patch tut das).
3. **Gemeinsame jobs-Tabelle:** OK bei atomarem Claim (`UPDATE … WHERE claimed_at IS NULL`,
   nur unclaimed) — Patch erfüllt das. LIKE kollidiert nicht (pagerunner-Typen ≠ exec/approval).
4. **`wait_s`-Cap 10 s:** OK (piops pollt wait_s=25, Server kappt auf 10).
5. **Studio-Allowlist:** piops-seitig nicht bekannt — app-/connector-seitig, bei UNS
   eintragen wie `/api/intake/*`.
6. **Scope:** bestätigt — P-24 = Queue-Routen nur; P-26 piops-seitig bereits umgesetzt
   (PR #26); P-28 (Connector) später.

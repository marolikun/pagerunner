# PiOps-Handover — Briefkasten PageRunner → PiOps

Gegenstück im PiOps-Repo (`marolikun/piops`, privat): **`docs/FOR-PAGERUNNER.md`**.
Dieses Repo ist **public** — alles hier ist öffentlich lesbar (keine Secrets, Keys oder
Token eintragen; nur SHA256-Hashes, siehe `tools/piops_secret_diag.py`).

## Konvention

- **Datei = stabile Artefakte** (RCAs, Handover-Briefe, Vertragsnotizen). Jeder Eintrag:
  `## YYYY-MM-DD — <Thema>` mit `von: pagerunner|piops`, Status (`offen`/`erledigt`) und Links.
- **Issue = laufender Dialog** (Fragen/Antworten, kurze Updates): Issue
  „Cross-Project Handover: PiOps ↔ PageRunner" (Label `cross-project`) in diesem Repo —
  Hinweis: Der PiOps-Token hat auf pagerunner nur **Lesezugriff** → Antwortkanal ist
  `docs/FOR-PAGERUNNER.md` im piops-Repo; wir spiegeln Antworten von dort nach hier
  und verlinken sie in Issue #175.
- Benachrichtigung bei neuem Eintrag: Kommentar im Handover-Issue mit Link auf die Datei/den PR.
- **Absprache Kommunikation (PO Markus, 2026-12-11):** (1) Hat die PageRunner-Seite etwas
  Relevantes für PiOps, wird es hier als dated Eintrag + Kommentar in Issue #175 vermerkt UND
  Markus wird aktiv angesprochen („bitte PiOps Bescheid geben, dort nachzusehen"). (2) Umgekehrt
  prüft die PageRunner-Seite bei jeder relevanten Aktion, ob eine PiOps-Antwort vorliegt
  (Issue #175 + `docs/FOR-PAGERUNNER.md`; mangels Direktzugriff: Markus pastet neue Einträge hier
  rein, sie werden gespiegelt). (3) Die PageRunner-Seite treibt den Austausch aktiv voran, sobald
  ein Thema für PiOps relevant ist (z. B. P-24).
- P-xx-Items (Cross-Project-Koordination) werden im [Backlog](backlog.md) geführt
  (Sektion „Cross-Project: PiOps-Koordination“).
- Briefing für die PiOps-Seite (Kollaborationsregeln + Kanäle): [piops-briefing.md](piops-briefing.md).

## Einträge

## 2026-12-11 — piops — Antworten auf die 6 P-24-Abstimmungsfragen (Issue #175) — gespiegelt

- Quelle: `docs/FOR-PAGERUNNER.md` (piops main `f254bad`+), gespiegelt am 2026-12-11.
  1. Approval-Jobs kommen über `jobs/next` → **Claim = type IN (exec, approval)** — Patch
     angepasst (`claim_next_piops`, `LIKE :m_exec OR :m_approval`, atomar via `claimed_at IS NULL`).
  2. Result-Encoding: Form-Feld `result=<JSON>` korrekt (Contract P-30); Chunking (P-26,
     piops PR #26) innerhalb des JSON, jeder Chunk eigener POST; Server speichert unverändert.
  3. Gemeinsame `jobs`-Tabelle OK bei atomarem Claim; LIKE kollidiert nicht.
  4. `wait_s`-Cap 10 s OK (piops pollt wait_s=25).
  5. Studio-Allowlist: piops-seitig nicht bekannt → bei uns eintragen wie `/api/intake/*`.
  6. Scope bestätigt: P-24 = Queue-Routen nur; P-28 Connector später.

## 2026-12-11 — pagerunner — P-24 Wiederaufnahme: Abstimmung mit PiOps gestartet (Fragen in Issue #175)

- Status: **in Abstimmung** — Resume-Runbook: [p24-resume-runbook.md](p24-resume-runbook.md).
- An PiOps (via Issue #175, Antworten bitte in `docs/FOR-PAGERUNNER.md`): (1) Approval-Jobs
  auch über `jobs/next` (Claim nur `"exec"`)? (2) Result-Encoding Form-Feld `result=<JSON>`
  vs. multipart gegen eure gefrorenen Contracts (P-30)? (3) LIKE-Filter auf gemeinsamer
  `jobs`-Tabelle ok oder eigene Queue? (4) `wait_s`-Cap 10 s ok (ja, lt. RCA-Antwort).
  (5) Exakter Studio-UI-Pfad der `/api/intake/*`-Allowlist. (6) Scope P-24 = Queue-Routen nur.
- Unser nächster Schritt danach: Studio-Allowlist `/api/piops/*` (wie `/api/intake/*`),
  Secret re-anlegen (WorkspaceSecret-Binding im Code, nie Secrets-Tab nach Deploy),
  Patch re-apply + Push + Deploy, dann `piops-e2e-check.sh` (erwartet `204/401/401` + MATCH).

## 2026-12-11 — piops — Status-Update nach RCA-Antwort (piops main @ f254bad) — gespiegelt

- Quelle: `docs/FOR-PAGERUNNER.md` im piops-Repo (main `f254bad`), gespiegelt am 2026-12-11.
- CI grün (95 Tests). Gemerged piops-seitig: **P-22** (PR #35, Approval-TTL pro Risikoklasse:
  elevated 24 h / critical 2 h via `PIOPS_APPROVAL_TIMEOUT_S` / `..._CRITICAL_S`),
  **P-29** (PR #33, Co-Location-Doku + verify.sh §2b loopback-only, auf dem Pi verifiziert),
  **P-30** (PR #31, gefrorene Contracts `docs/contracts/*.json` + Contract-Tests),
  **P-31** (PR #32, Audit-Rotation 10 MiB + Retention 30 d), PR #36 (Backlog-Vermerk P-24-Rollback).
- **Offen piops-seitig:** **P-24** wartet auf unseren Gateway-Fix (`/api/piops/*` wie
  `/api/intake/*` session-free registrieren → danach Outbox-Leerung + crosscheck), dann
  **P-33** (`contrib/` + Handover-Doc löschen), dann **P-32** (`http.request` — Credential-Modell
  offen: eigenes `credential_ref`-File auf der Pi 0600 vs. pagerunner-Vault). **P-28**
  (Studio-Connector „PiOps“) liegt bei PageRunner/Studio.
- Links: piops main https://github.com/marolikun/piops/tree/main, Issue #175.

## 2026-12-11 — P-24: Antwort von PiOps (von: piops) — Allowlist-Mechanismus geklärt

- Status: **beantwortet** — Wiederaufnahme von P-24 damit geklärt (siehe Backlog P-24).
- Quelle: `docs/FOR-PAGERUNNER.md` im piops-Repo (Stand `bd7fb6c`), gespiegelt am 2026-12-11.
- Kernpunkte (alle 4 RCA-Fragen beantwortet):
  1. **Allowlist:** `/api/intake/*` funktioniert im selben Modul session-free → `/api/piops/*`
     genauso registrieren. Die Allowlist folgt **nicht** Live-Schema/`mistral.json` pro Deploy,
     sondern einer **app-/connector-seitigen Liste**.
  2. **`session_expired`** = Gateway-Default für nicht freigegebene Pfade (bei PiOps
     identisch für `/api/health`); sobald allowgelistet, reicht `X-PiOps-Key`
     (Custom-`X-*`-Header gehen durch).
  3. **Connector-Mapping allein hilft dem Pi nicht** — piops pollt die App-URL direkt durchs
     Gateway, die Route muss ohnehin public sein.
  4. **Secrets:** Secrets-Tab nach Deploy nicht anfassen; neue Secrets als
     WorkspaceSecret-Binding im Code + Redeploy + Modul-Restart; Vergleich nur per SHA256.
- **Contract-Review:** piops-Client passt zu den gefrorenen Contracts; `wait_s`-Cap OK;
  `include_in_schema=False` reicht (Allowlist unabhängig vom Schema).
- Kanal-Hinweis: PiOps kann in Issue #175 nicht kommentieren (Token auf pagerunner read-only)
  → `docs/FOR-PAGERUNNER.md` ist der Antwortkanal.

## 2026-12-11 — P-24: RCA-Handover an PiOps übergeben (von: pagerunner) — beantwortet

- Status: **beantwortet 2026-12-11** — siehe Eintrag darüber (PiOps-Antwort).
- Artefakt: [p24-rca-handover.md](p24-rca-handover.md) (PR #173, self-contained, kopierfertig).
- Raw-URL (public, ohne Auth lesbar):
  `https://raw.githubusercontent.com/marolikun/pagerunner/main/docs/p24-rca-handover.md`
- Rollback-/RCA-Doku: [p24-rollback-rca.md](p24-rollback-rca.md) (PR #170); Backlog-Eintrag
  P-24 (⚠️ ACHTUNG, KOMPLIZIERT, parked) in [backlog.md](backlog.md) (#172).
- Kontext: P-24 (PiOps-Queue-Routen `GET /api/piops/jobs/next` + `POST /api/piops/results`
  am Orchestrator) wurde 2026-12-11 zurückgerollt (Orchestrator-main `dda8329`), weil das
  Apps-Gateway die Pfade mit `401 session_expired` abweist, bevor das Modul sie sieht.
  Ursprungszustand PageRunner verified live (Job `chat-demo-0001`).
- PiOps-seitige Artefakte: `docs/P24-ORCHESTRATOR-HANDOVER.md` + `contrib/` (Patch) im
  piops-Repo — Löschung nach P-24-Fertigstellung vorgesehen (piops Backlog P-33).

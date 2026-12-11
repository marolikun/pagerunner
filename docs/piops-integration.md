# PiOps — Schwesterprojekt auf dem Pi (Übergabe-Brief, Stand 2026-12-10)

Quelle: Übergabe von `marolikun/piops` (main `164ae90`, privat — security-relevante Deploy-Details).
Dieses Dokument ist die PageRunner-seitige Kopie der Schnittstellen-Beschreibung, damit beide
Projekte koordiniert bleiben (Backlog-IDs piops-seitig: P-xx, hier: B-xx).

## Was ist PiOps?

Outbound-only **Host-Agent** auf demselben Raspberry Pi 5 (neben PageRunner). PiOps pollt eine
Job-Queue, führt **nur whitelistete Befehle** aus (nie freie Shell), auditiert jeden Lauf (JSONL)
und reportet das Ergebnis zurück. Kein eingehender Port; Health nur auf `127.0.0.1:8081`.
Auf dem Pi verifiziert (`verify.sh` ALL CHECKS PASSED; crosscheck 25/26 — einziger offener Punkt
ist die Orchestrator-Auth für die `/api/piops/*`-Pfade, siehe „Was wir brauchen").

## Funktionsstand (10 whitelistete Befehle)

- **read-only** (sofort, ohne Approval): `disk.usage`, `memory.usage`, `temperature.read`,
  `network.status`, `service.status`, `logs.tail` (Log-Allowlist)
- **routine**: `system.update` (apt update + full-upgrade)
- **elevated** (Approval im Chat, 24 h TTL): `service.restart`, `repo.update`
  (`git pull --ff-only` als Repo-Owner + Service-Restart — Self-Update-Deploy)
- **critical** (immer Approval): `reboot.host`
- Sicherheit: `unknown_command`/`validation_error` als Rejection, Arg-Allowlists, `shell=False`,
  Timeout, Output-Truncation, **Secret-Scrubbing** (API-Key + `/etc/*/env`-Werte werden in
  Output/Audit/Result redactet), Outbox-Retry bei Netzausfall, Idempotenz (`processed.json`)

## Schnittstelle (Queue-Vertrag)

- Poll: `GET {PIOPS_JOB_ENDPOINT}` (~30 s; `wait_s`-Long-Poll geplant), Report: `POST {PIOPS_RESULT_ENDPOINT}`
- Auth-Header: `Authorization: Bearer <key>` **und** `X-PiOps-Key: <key>` (Apps-Gateway streift
  Authorization — Dual-Key wie PageRunner B-31)
- Job: `{job_id, type: "exec", command_ref, args, risk_class?}`; Approval-Job:
  `{type: "approval", target_job_id, approved, approved_by}`
- Result: `{job_id, status: success|failed|rejected|approval_required, exit_code, output, error{taxonomy}}`
- Orchestrator-seitig geplant: dedizierte Pfade `GET /api/piops/jobs/next` + `POST /api/piops/results`
  (P-24) — piops-seitig nur env-Endpoints umstellen

## Geplante Ausbaustufen (piops-seitig)

- **P-26**: Result-Chunking (`part`/`part_size`, Default 0/800) + `wait_s`-Long-Poll
  (Gateway kappt sonst ~2,4 KB) — entspricht PageRunner B-58
- **P-32**: `http.request` als whitelisted Command — Geräte-APIs (JSON GET/POST) über PiOps,
  Host-Allowlist `PIOPS_ALLOWED_HOSTS`, `credential_ref` statt Klartext (Vault-Synergie mit
  PageRunner), Approval je nach Risk-Class
- **P-23**: Boot-Report nach `reboot.host`; **P-28**: Studio-Connector „PiOps"
  (`enqueue_piops_job`/`get_piops_result`); **P-29–P-31**: Co-Location-Doku, gefrorene Contracts
  in `docs/contracts/`, Audit-Retention

## Mirror im PageRunner-Repo

Der Orchestrator-Patch ist gespiegelt als `tools/patches/orchestrator-piops-routes.patch` (Basis-Fixtures unter `tests/fixtures/orchestrator_*_2bc449e.py.txt`, Apply-Test in `tests/test_orchestrator_patches.py`). Apply auf dem Pi: `git -C ~/pagerunner-orchestrator apply tools/patches/orchestrator-piops-routes.patch` (aus diesem Repo) statt aus dem piops-Repo.

**Wichtig (live RCA 2026-12-10/11):** Die `/api/piops/*`-Routen müssen **schema-sichtbar** bleiben (kein `include_in_schema=False`) — notwendige, aber **nicht hinreichende** Bedingung: auch schema-sichtbar wurden sie am Apps-Gateway mit `session_expired`-401 abgewiesen und erreichten das Modul nie (Modul-Log leer), während `/api/jobs/next` durchgeht. Die Gateway-Allowlist folgt offenbar weder dem Live-Schema noch `mistral.json`-Routen pro Deploy. Details + Rollback: `docs/p24-rollback-rca.md`. Routen sind durch den eigenen `X-PiOps-Key` geschützt.

## Was wir von PageRunner-Seite brauchen

1. **P-24**: Orchestrator akzeptiert `X-PiOps-Key` auf den `/api/piops/*`-Pfaden
   — **PARKIERT 2026-12-11 nach Rollback.** Live-RCA: die Routen sind deployt und schema-sichtbar
   (Commit `aa80f7f`), werden aber am Apps-Gateway mit `session_expired`-401 abgewiesen und
   erreichen das Modul nie (Modul-Log bleibt leer für `/api/piops/*`, während `/api/jobs/next`
   durchgeht). `mistral.json`-Routen (`{"path": "/api/piops/..."}`) änderten daran nichts.
   Workspace-Secret `piops_api_key` verifiziert (`VERDICT: MATCH`), Modul-Env ok.
   → Wiederaufnahme: Gateway-Allowlist klären (App-Level-Routes in Studio / Route-Syntax) —
   Details in `docs/p24-rollback-rca.md`. Rollback siehe dort.
2. Repo-Zugriff: Collaborator (write) auf `marolikun/piops` für den Assistenten — Repo nicht public

## Spielregeln fürs Zusammenspielen

- Nur `command_ref` + `args`, nie Kommando-Strings; neue Befehle nur per PR im piops-Repo
- Approvals für elevated/critical immer über Chat
- Keine Secrets in Jobs/Logs/Chat
- PiOps-Doku (piops-Repo): `README.md`, `docs/product.md`, `docs/architecture.md`,
  `docs/HANDOVER.md`, `docs/backlog.md` (IDs P-xx); Verträge: `docs/contracts/`

## Relevante PageRunner-Features für die Kopplung

- **B-59 `post`-Step**: raw HTTP POST (CGI/JSON) mit Guards — ideal für P-32-Geräte-APIs
- **B-21 Monitor-Jobs**: `watch_selector`/`watch_what` gegen Geräte-Statusseiten oder JSON-APIs
- **B-47/B-68 Profil-Backup** (Fernet-Vault-Key) und **B-51/B-56** Session-Handling — Vault-Synergie mit `credential_ref`
- **B-36 Bot-Detection**, **B-27 Politeness-Pacing** (per-Host-Delay) — ebenso für API-Calls gegen Geräte relevant
- **B-64 pi-runner**: Self-hosted CI auf dem Pi (Label `pi`) — Pattern auch für piops-CI nutzbar
- Orchestrator-Bridge: PageRunner pollt `/jobs/next` + reportet `/results`; piops soll die
  piops-Pfade `/api/piops/jobs/next` + `/api/piops/results` bekommen (P-24)

Rollback + RCA-Checkliste zum 401-Vorfall 2026-12-10: siehe [p24-rollback-rca.md](p24-rollback-rca.md).

# PiOps-Handover — Briefkasten PageRunner → PiOps

Gegenstück im PiOps-Repo (`marolikun/piops`, privat): **`docs/FOR-PAGERUNNER.md`**.
Dieses Repo ist **public** — alles hier ist öffentlich lesbar (keine Secrets, Keys oder
Token eintragen; nur SHA256-Hashes, siehe `tools/piops_secret_diag.py`).

## Konvention

- **Datei = stabile Artefakte** (RCAs, Handover-Briefe, Vertragsnotizen). Jeder Eintrag:
  `## YYYY-MM-DD — <Thema>` mit `von: pagerunner|piops`, Status (`offen`/`erledigt`) und Links.
- **Issue = laufender Dialog** (Fragen/Antworten, kurze Updates): Issue
  „Cross-Project Handover: PiOps ↔ PageRunner" (Label `cross-project`) in diesem Repo —
  PiOps antwortet dort als Kommentar oder spiegelt die Antwort nach `docs/FOR-PAGERUNNER.md`.
- Benachrichtigung bei neuem Eintrag: Kommentar im Handover-Issue mit Link auf die Datei/den PR.
- P-xx-Items (Cross-Project-Koordination) werden im [Backlog](backlog.md) geführt
  (Sektion „Cross-Project: PiOps-Koordination“).
- Briefing für die PiOps-Seite (Kollaborationsregeln + Kanäle): [piops-briefing.md](piops-briefing.md).

## Einträge

## 2026-12-11 — P-24: RCA-Handover an PiOps übergeben (von: pagerunner) — offen

- Status: **offen** — Antwort von PiOps ausstehend (Frage: Apps-Gateway-Allowlist für
  `/api/piops/*`; 4 konkrete Fragen siehe unten).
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

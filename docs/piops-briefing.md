# Briefing: Kollaboration PiOps ↔ PageRunner (Vibe, marolikun/pagerunner)

Ziel: asynchroner, nachvollziehbarer Austausch zwischen den beiden Projekten
auf derselben Pi — ohne Sync-Calls, alles schriftlich in GitHub.
(Kopie dieses Briefings wird dem PiOps-Projekt übergeben; Gegenstück dort:
`docs/FOR-PAGERUNNER.md` im piops-Repo.)

## 1) Kanäle

- **Dialog** (Fragen/Antworten/Updates): GitHub-Issue **#175** in `marolikun/pagerunner`
  (public): https://github.com/marolikun/pagerunner/issues/175 — Kommentare.
  Label: `cross-project`.
- **Stabile Artefakte** (RCAs, Handover-Briefe, Entscheidungen):
  [PIOPS-HANDOVER.md](PIOPS-HANDOVER.md) in diesem Repo (public) ↔
  `docs/FOR-PAGERUNNER.md` im piops-Repo.
  Jeder neue Datei-Eintrag wird zusätzlich als Kommentar in Issue #175 verlinkt.

## 2) Format pro Eintrag

```
## YYYY-MM-DD — <Thema>
von: piops|pagerunner | Status: offen|erledigt | Links (Issue/PR/raw-URL)
```

## 3) Harte Regeln

- Nie Secrets/Keys/Token/PAT in Issues, Dateien, Chat oder Logs — nur
  SHA256-Hashes (Vorbild: `tools/piops_secret_diag.py`).
- `marolikun/pagerunner` ist **public** → alles dort ist öffentlich lesbar.
- Nie nach GitHub-Zugangsdaten von Markus fragen. Tokens/Keys werden lokal
  auf der Pi eingegeben (`read -s`); `/etc/pagerunner/env` und `/etc/piops/env`
  sind root-only 0640 (Edit nur via `sudo sed -i`).
- Die PageRunner-Seite hat Lese-/Schreibzugriff auf alle drei Repos
  (pagerunner, pagerunner-orchestrator, piops), schreibt in `piops` /
  `pagerunner-orchestrator` aber **nur mit explizitem OK von Markus**.

## 4) Aktuell offen

- **P-24 (⚠️ ACHTUNG, KOMPLIZIERT)**: PiOps-Queue-Routen am Orchestrator
  (`GET /api/piops/jobs/next`, `POST /api/piops/results`) → `401 session_expired`
  am Apps-Gateway, Request erreicht das Modul nie. Rollback ist durch
  (Orchestrator-main `dda8329`), PageRunner-Ursprungszustand verified
  (Job `chat-demo-0001`). Vollständige RCA + 4 konkrete Fragen an PiOps:
  [p24-rca-handover.md](p24-rca-handover.md) — raw:
  `https://raw.githubusercontent.com/marolikun/pagerunner/main/docs/p24-rca-handover.md`
  → Antwort bitte als Kommentar in Issue #175 ODER als Eintrag in
  `docs/FOR-PAGERUNNER.md` (wird von uns nach `PIOPS-HANDOVER.md` gespiegelt).

## 5) Arbeitsstil (beide Seiten identisch)

- Deutsch, knapp. Copy-pastebare kurze Befehlsblöcke: base64-One-Liner statt
  langer Heredocs (`echo '…' | base64 -d > file`); JSON allein pasten und mit
  `python3 -m json.tool` prüfen; `q` beendet Pager.
- PR-Workflow: Branch `vibe/<slug>-4c0554` ab `origin/main`, pushen, **Draft-PR**
  (Template `.github/PULL_REQUEST_TEMPLATE.md` vollständig ausfüllen);
  Markus reviewt und merged selbst in der UI (Squash), Branches löscht er selbst.
- Contracts (`docs/contracts/*.json`) sind gefroren; Änderungen nur
  **additiv** (optionale Felder) + koordinierter PR in beiden Repos.
- Cross-Project-Items (P-xx) werden im [Backlog](backlog.md) geführt
  (Sektion „Cross-Project: PiOps-Koordination (P-xx)").

# P-24: Rollback-Anleitung + RCA-Checkliste (Stand 2026-12-10, nach dem 401-Vorfall)

## Update 2026-12-11 — PiOps-Antwort: Gateway-Allowlist-Mechanismus geklärt

PiOps hat die RCA ([p24-rca-handover.md](p24-rca-handover.md)) beantwortet (Eintrag in
`docs/FOR-PAGERUNNER.md` im piops-Repo, gespiegelt in [PIOPS-HANDOVER.md](PIOPS-HANDOVER.md)):

1. Die Allowlist folgt **nicht** Live-Schema/`mistral.json` pro Deploy, sondern einer
   **app-/connector-seitigen Liste**. `/api/intake/*` funktioniert im selben Modul
   session-free → `/api/piops/*` **genauso registrieren** (dort, wo `/api/intake/*` freigegeben wurde).
2. `401 {"error":"session_expired"}` ist der **Gateway-Default für nicht freigegebene Pfade**
   (Request erreicht das Modul nie — Modul-Log bleibt leer). Sobald allowgelistet, reicht
   `X-PiOps-Key` (Custom-`X-*`-Header gehen durchs Gateway).
3. Connector-Mapping allein hilft dem Pi nicht — piops pollt die App-URL direkt durchs
   Gateway, die Route muss ohnehin public sein.
4. Secrets-Tab nach Deploy **nicht** anfassen; neue Secrets als WorkspaceSecret-Binding im
   Code + Redeploy + Modul-Restart; Werte write-only, Vergleich nur per SHA256.

Contract-Review von PiOps: Client passt zu den gefrorenen Contracts, `wait_s`-Cap OK,
`include_in_schema=False` reicht (Allowlist unabhängig vom Schema).

## Aktueller Stand (2026-12-10 ~00:05)

- **Lokal auf der Pi alles ok**: manuelle `--job-file`-Jobs, Health, self-hosted GH-Runner, Unit-CI.
- **Cloud-Queue kaputt**: Pi bekommt 401 auf `GET /api/jobs/next` (ORCH/Pagerunner) UND `/api/piops/*`.
  Auslöser heute Nacht: Studio-Edits am Modul `api` (Secrets/Env-Tab) um ~23:23 — danach löst das
  Modul offenbar keine Workspace-Secrets mehr auf (`orch_api_key` = None → 401 im Modul-Log).
- Workspace-Secrets selbst sind heil: `piops_secret_diag.py` meldet `VERDICT: MATCH` für
  `secret:workspace:piops_api_key` vs Pi-Key; `secret:workspace:orch_api_key` lesbar (Hash ok).
- Gateway-Routing: `/api/jobs/next` erreicht das Modul (steht im Log), `/api/piops/*` und
  `/api/xyz` nicht → Gateway leitet nur registrierte/schema-sichtbare Pfade durch
  (PR #169 hat `include_in_schema=False` entfernt; ob der 2844385-Deploy wirklich live ist,
  ist Teil der RCA unten).

## Was P-24 überall angelegt hat (für sauberes Trennen/Rollback)

| Wo | Was | Rollback |
|---|---|---|
| Orchestrator-Repo (GitHub) | Commits `07050ea` (P-24-Patch), `6701155` (.mistral gitignore), `2844385` (schema-visible) auf `main` | `git revert 2844385 6701155 07050ea && git push origin main` + `mistral apps deploy --yes --json` |
| pagerunner-Repo | PR #166 (Patch-Mirror + Fixtures + Tests), #167 (diag-Tool), #168 (e2e-Tool), #169 (schema-fix) — alles inert ohne Apply | PRs mergen/closen; schaden nicht |
| Studio Workspace `860ea90f` | Secret `piops_api_key` | Secrets Manager → löschen |
| Studio App → production → Modul `api` | evtl. manuell angelegte Secrets/Env-Einträge (`PIOPS_API_KEY`, evtl. geänderte `ORCH_API_KEY`/`MISTRAL_SECRETS_ENABLED`) | Einträge entfernen bzw. auf den Stand von vor 23:23 zurücksetzen; `MISTRAL_SECRETS_ENABLED=true` und `ORCH_API_KEY=secret:workspace:orch_api_key` (Referenz, kein Klartext) müssen drin bleiben |
| Pi `/etc/piops/env` | `PIOPS_API_KEY`, `PIOPS_JOB_ENDPOINT`, `PIOPS_RESULT_ENDPOINT` (0640 root:piops) | Datei/Einträge löschen oder stehen lassen (harmless ohne Routen); `sudo systemctl restart piops` |
| Pi git config | `url."https://github.com/".insteadOf = git@github-orch:`, `credential.helper = cache --timeout=3600` | `git config --global --unset url."https://github.com/".insteadOf`; PAT im Cache läuft ab; PAT in GitHub-UI löschen (Fine-grained tokens) |
| Pi `~/.mistral/bin` | mistral CLI v0.23.0 | `rm -rf ~/.mistral` + Zeile aus `~/.bashrc` |
| Pi | piops-Service läuft mit den neuen Endpoints (401t im Loop, Outbox pending) | nach Orchestrator-Rollback: Routen weg → 404; Outbox bleibt pending (wie vor P-24) |

**Rollback-Reihenfolge (sicherste):** 1) Studio Modul `api` Secrets/Env auf Pre-23:23-Stand
(`MISTRAL_SECRETS_ENABLED=true`, `ORCH_API_KEY` als Referenz, keine Klartext-Keys) → Modul-Restart →
Pagerunner-Intake wieder 204 prüfen. 2) Orchestrator `git revert` + push + deploy → piops-Routen weg.
3) Studio-Secret `piops_api_key` löschen, Pi `/etc/piops/env` bereinigen, piops restarten.

## RCA-Checkliste für morgen (in dieser Reihenfolge)

1. **Welcher Commit läuft live?** Studio → App → Deploy-Runs: steht `2844385` als letzter erfolgreicher Run?
   Pi: `mistral apps deploy --yes --json 2>/dev/null | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d.get("ok"),(d.get("commit") or {}).get("sha"),d.get("error"))'`
2. **Modul-Env im Studio:** App → production → Modul `api` → Secrets/Env: komplette Namensliste
   (`MISTRAL_API_KEY`, `MISTRAL_SECRETS_ENABLED=true`, `ORCH_API_KEY` als `secret:workspace:orch_api_key`,
   `PIOPS_API_KEY` als `secret:workspace:piops_api_key` — Referenzen, kein Klartext).
3. **Workspace-Secrets:** Pi: `sudo grep '^PIOPS_API_KEY=' /etc/piops/env | python3 /opt/pagerunner/tools/piops_secret_diag.py --pi-env -`
   → erwartet `VERDICT: MATCH` + `secret:workspace:orch_api_key` vorhanden.
4. **Gateway vs Modul:** `curl` auf `/api/piops/jobs/next` (Dummy-Key) → dann
   `mistral apps logs api --since 3m | grep -i piops` — Linie vorhanden? nein → Gateway blockt
   (Routen-Registrierung/Schema), ja mit 401 → Modul hat Key nicht geladen (Schritt 2/3).
5. **Intake-Sanity:** `sudo journalctl -u pagerunner -n 30 --no-pager | grep -c 401` → 0 = ORCH heil.
6. **E2E:** `sudo -v; bash /opt/pagerunner/tools/piops-e2e-check.sh` → `RESULT: ALL PASS`.

## Bekannte Mechanik (live verifiziert 2026-12-10)

- Apps-Gateway streift `Authorization`/`X-Api-Key`, lässt Custom-`X-*`-Header durch → Dual-Key-Pattern.
- Gateway leitet nur OpenAPI-sichtbare Pfade ans Modul weiter (`include_in_schema=False` → 401 am Gateway).
- CLI v0.23 baut nur gepushte Commits („Only a pushed commit can be built") + sauberer Tree.
- Workspace-Secret-Namen werden kleingeschrieben normalisiert (`secret:workspace:piops_api_key`).
- Secret-Werte sind write-only; Vergleich nur per Hash (siehe `piops_secret_diag.py`).
- Modul-Restart nach Secret/Env-Änderung nötig (Redeploy via CLI reicht).

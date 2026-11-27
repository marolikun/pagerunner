# Webhook-Intake (Phase 3): Slack / E-Mail → PageRunner-Job auf dem Pi

Ziel: Du schreibst in Slack (oder eine E-Mail landet im Postfach), und der Pi führt den Job
aus — ohne manuelles Enqueue im Chat. Technisch landet alles auf dem **gleichen Intake-Endpunkt**
wie Phase 2: `POST /api/intake/jobs` (Operation `enqueue_pagerunner_job`).

## Architektur

```
Slack-Event / E-Mail ──▶ Mistral Studio Trigger ──▶ Agent (mit Connector "PiPageRunner")
                                                  │  enqueue_pagerunner_job → POST /api/intake/jobs
                                                  │  (Apps-Gateway authentifiziert als Workspace-Caller;
                                                  │   der Contract-Key ist hier NICHT nötig und kommt nie vor)
                                                  ▼
                              Queue im Orchestrator ──▶ Pi pollt GET /api/jobs/next
                                                  │  ausführen (C1/C2 serverseitig+lokal geprüft)
                                                  ▼
                              Result POST /api/results ──▶ Readback: GET /api/intake/results/{job_id}
                                                            (Connector-Tool get_pagerunner_result)
```

**API-Zugang (verifiziert 2026-11-26):** Die raw API erlaubt Webhooks/Trigger —
`GET /v1/webhooks` und `GET /v1/triggers` mit Workspace-Key (`Authorization: Bearer …`) liefern
**HTTP 200** (bestehender Slack-Webhook `sol-trigger-slack-v2`, verifiziert; Trigger-Muster
`event_source → handler "workflows" → start_workflow`, z. B. workflow `wake`). Die MCP-Tools
`list_webhooks`/`list_triggers` antworten dagegen mit 403 („org tier could not be found“) —
Tier-Lookup-Artefakt der MCP-Schicht, **kein** Plan-Gate. Erstellen/Lesen also bevorzugt per
`curl` auf dem Pi (Key aus `/etc/pagerunner/env`, nie in argv/history), Trigger anlegen mit
`POST /v1/triggers` (`handler: "workflows"`, `action: {"type": "start_workflow", "primitive_id": "<workflow-name>"}`).

**Warum Trigger → Agent und nicht roher Webhook direkt an die App?** Das Apps-Gateway
beantwortet unauthentifizierte Requests mit `401 session_expired` (verified 2026-11-23).
Connector-Aufrufe laufen dagegen als der eingeloggte Caller (Gateway setzt `x-apps-token`),
deshalb ist der Agent-mit-Connector der einzige bewährte server-seitige Weg. (Ein roher
Server-zu-Server-Webhook bräuchte zusätzlich ein eigenes Secret am Gateway — aktuell nicht
vorgesehen.)

## Einmalig in Studio einrichten (Klick-Anleitung)

1. **Agent anlegen:** Studio → Agents → „New agent". Dem Agenten den HTTP-Connector
   **PiPageRunner** (`pipagerunner_0cc8`) anhängen (Tools: `health`, `enqueue_pagerunner_job`,
   `get_pagerunner_result`). System-Prompt siehe unten.
2. **Trigger anlegen:** Studio → Triggers → „New trigger".
   - Quelle z. B. **Slack** (Slack-App in der Slack-Console anlegen, Event Subscription /
     Slash Command auf die Trigger-URL aus Studio richten) oder **E-Mail** (connected inbox).
   - Aktion: „Start conversation with agent <dein Agent>“ — die Slack-Nachricht / der
     E-Mail-Betreff+Body wird als User-Message an den Agenten gegeben.
3. **Fertig.** Test: Slack-Nachricht im Channel posten.

## System-Prompt-Template für den Agenten (paste-ready)

Für komplexere Aufgaben („geh auf Seite X, such das Formular, füll aus, Screenshot“) siehe
[agent-task-loop.md](agent-task-loop.md) (B-48, agent-geführter Browse-Loop mit Guardrails).

```
Du bist der PageRunner-Intake-Agent. Aufgabe: Aus der Nutzernachricht (Slack/E-Mail) einen
PageRunner-Job bauen und mit dem Tool enqueue_pagerunner_job in die Queue legen.

Regeln:
- Job-Schema strikt einhalten (docs/contracts/job.schema.json). Envelope:
  {"job_id": ..., "type": "screenshot", "url": ..., "payload": {gesamter Job, identische job_id}}.
- job_id: immer frisch, z. B. "slack-<zeitstempel>" (409 bei Dopplung — dann neu versuchen).
- type "screenshot" für "mach einen Screenshot von X". Viewport klein halten
  (480x300, image_format jpeg, image_quality 15, full_page false), damit Antworten klein bleiben.
- NIEMALS Credentials/Zugangsdaten entgegennehmen oder in den Job packen. Login-Jobs nur,
  wenn der Nutzer es ausdrücklich verlangt (C2, Credentials liegen nur auf dem Pi).
- Feldwerte NIEMALS als Klartext im Chat oder im Job — nur `value_ref`-NAMEN aus dem Pi-Profil
  (`pagerunner profile list`). Aliase/Alternativen (z. B. „die Alias-E-Mail“) auf den passenden
  Namen mappen, z. B. `value_ref: "email_alias"` statt `"email"`. Fehlt ein Eintrag, Job mit
  `profile_value_missing` fehlschlagen lassen, Nutzer um `profile set <ref>` auf dem Pi bitten
  und Job neu enqueuen — niemals den Wert selbst in den Chat schreiben.
- Site-Profile (B-30): „mit meinem Arbeits-Profil“ / „privat“ → optionales Job-Feld
  `"profile": "arbeit"` (Name aus `site_profiles.json` auf dem Pi; die Felder bleiben logisch,
  z. B. `"value_ref": "email"`).
- Banking/Payment-Anfragen immer ablehnen (wird serverseitig sowieso mit 422 abgelehnt, C1).
- Antworte nach dem Enqueue kurz: job_id + 201/Fehler. Kein Screenshot-Bild in den Chat laden.
```

## Beispiel-Ablauf

Slack: `Screenshot von https://www.rp-online.de, job live-slack-0001`
→ Agent baut Job (accept_cookies=true default; Overlay wird automatisch weggeklickt, PR #32)
→ `enqueue_pagerunner_job` → `201 {"queued":"live-slack-0001"}`
→ Pi claimt, führt aus, Journal loggt `job succeeded` mit `final_url`/`screenshot`
→ Readback im Chat: `get_pagerunner_result(job_id="live-slack-0001", screenshot=false)`
→ Screenshot-Datei liegt auf dem Pi: `/var/lib/pagerunner/artifacts/live-slack-0001.jpg`

## Sicherheit (unverhandelbar, wie überall)

- **C1 (Banking/Payment) wird serverseitig im Intake mit 422 abgelehnt** — siehe Patch
  `tools/patches/orchestrator-intake-connector.patch` (`_FORBIDDEN_URL_PARTS`); zusätzlich
  prüft der Pi lokal (`job_rejected`).
- **Keine Credentials** in Slack/E-Mail/Chat — Login-Jobs (C2) brauchen
  `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` + Host-Allowlist und holen Credentials nur vom Pi.
- Der Intake-Endpunkt bleibt **gateway-auth-only** (`dependencies = ()` im Intake-Package,
  fail-closed; Guard-Test in `tests/test_orchestrator_patches.py` verhindert Abschwächung).
- job_id-Dopplungen → `409` (Agent soll frische IDs bauen).

## Verifikation nach dem ersten Trigger

```bash
# auf dem Pi: wurde der Job geclaimt und geloggt?
sudo journalctl -u pagerunner --since "10 minutes ago" --no-pager | grep "live-slack-0001" | tail -5
ls -la /var/lib/pagerunner/artifacts/live-slack-0001.jpg
# im Chat: Ergebnis ohne Bild
# get_pagerunner_result(job_id="live-slack-0001", screenshot=false)
```

## Polling-Regel für Agenten (B-39: Connector-Gateway-429 vermeiden)

Das Vibe-Connector-Gateway limitiert Tool-Aufrufe: schnelle Polling-Schleifen auf
`get_pagerunner_result`/`health` answered es mit **HTTP 429 „rate limit exceeded"**
(beobachtet 2026-11-27: 60-s-Fenster, Reset im Fehler genannt; Auslöser waren Bursts von
10–120 Calls/Runde, weil es in der Sandbox kein `sleep` gibt). Regeln für jeden Agenten,
der den `PiPageRunner`-Connector benutzt:

1. **Long-Poll statt Polling-Schleife:** `get_pagerunner_result(job_id, wait_s=5..10)` —
   der Server hält eine Anfrage bis zu `wait_s` Sekunden offen (Cap serverseitig
   `INTAKE_WAIT_S_MAX`, default `10`, Default beim Auslassen `INTAKE_DEFAULT_WAIT_S`).
   Eine Anfrage statt vieler 404-Roundtrips. **Gemessen live 2026-11-27:** `wait_s=10`
   hält zuverlässig und antwortet korrekt; längere Wartezeiten (≥ ~15–20 s) schneidet das
   Gateway ab („did not answer") — deshalb `wait_s` klein halten und nach einem Cut/einem
   404 einfach erneut mit `wait_s` anfragen.
2. **Nie Bursts:** keine engen Schleifen mit 10+ Calls pro Runde; nach jedem 404 ohne
   `wait_s` mindestens einige Sekunden Abstand (Backoff mit Jitter: Wartezeit pro Versuch
   verdoppeln, z. B. 2 s → 4 s → 8 s → …, gedeckelt, plus Zufalls-Jitter).
3. **Bei 429 sofort stoppen:** nicht retryn; die im Fehler genannte Reset-Zeit abwarten
   (entspricht `Retry-After`), dann erst weiter. Ein 429 ist temporär (eigenes Kontingent),
   kein Datenverlust — Jobs laufen unabhängig weiter.
4. **Sparsam mit Extras:** `screenshot=false` für reine Status-Abfragen; `health` nur
   gelegentlich (z. B. vor dem Enqueue), nicht in Schleifen.

## Grenzen / nächste Schritte

- Trigger-Latenz (Sekundenbereich) ist normal; der Pi pollt alle `PAGE_RUNNER_POLL_INTERVAL_S` (5 s).
- Große Screenshots nie in Slack/Chat laden — Readback mit `screenshot=false` oder
  `part`/`part_size`, Bild nur per SFTP vom Pi holen.
- Rate-Limiting/Quota pro Absender ist noch offen (Backlog).
- B-39: Long-Poll serverseitig umgesetzt und **live verifiziert 2026-11-27** (`wait_s` am
  Readback, Orchestrator-PR #2 + Cap-PR #3): eine einzelne `wait_s`-Anfrage lieferte das
  fertige Ergebnis in einem Call; Gateway-Request-Timeout live gemessen: `wait_s=10` hält
  sicher, ≥ ~15–20 s wird vom Gateway abgeschnitten → Cap-Default `INTAKE_WAIT_S_MAX=10`,
  Agenten nutzen `wait_s=5..10`.

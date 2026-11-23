# Studio HTTP-Connector: Chat/Vibe → PageRunner-Queue (Phase 2)

Ziel: Aus Le Chat / Vibe (oder einem Workflow) per natürlicher Sprache einen Job in die
Cloud-Queue legen — ohne dass irgendein Key im Chat auftaucht.

Wie es technisch läuft:

- Der Orchestrator hat die Intake-Route **`POST /api/intake/jobs`** mit
  `operation_id="enqueue_pagerunner_job"` (Patch
  `tools/patches/orchestrator-intake-connector.patch`). Sie ist **nur gateway-authentifiziert**
  (gültiger Workspace-Key als `X-Api-Key`) — der Contract-Key (`ORCH_API_KEY`) wird hier
  bewusst NICHT verlangt, damit Chat-Nutzer enqueuen können, ohne den Key zu kennen.
  Banking/Payment-URLs werden schon beim Intake abgelehnt (Stage C1, serverseitig).
- In Studio wird ein **HTTP-Connector** angelegt, der das OpenAPI-Spec der App importiert
  (`docs/orchestrator-intake.openapi.json` in diesem Repo). Daraus entsteht das MCP-Tool
  **`enqueue_pagerunner_job`** — usable in Agenten (Le Chat) und in Vibe.
- Der Connector speichert die Auth als Credential in Studio (Header `X-Api-Key`, Wert =
  Workspace-API-Key, z. B. `pagerunner-deploy`). Der Key landet nie im Chat und nie im Repo.

## Einmalig in Studio (Klick-Anleitung)

Direktlink: https://console.mistral.ai/connectors?shareContext=%7B%22organizationId%22%3A%2271244f8a-710a-483f-9e17-5e0f6fc6726f%22%2C%22workspaceId%22%3A%22860ea90f-4513-4123-9d4f-60ba08c198e5%22%7D

1. **Connectors → + Add connector → Add a custom connector → HTTP**
2. **Server URL**: `https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run`
   ⚠️ **ohne** angehängtes `/api`! Das Gateway routet `/api` selbst zum Modul; die
   Spec-Pfade beginnen bereits mit `/api/…`. Steht in der Server-URL ebenfalls `/api`,
   ruft jedes Tool `/api/api/…` auf → lauter `404 {"detail":"Not Found"}`.
3. **Authentication**: leer lassen / Credential „default" (type none) — Gateway-Aufrufe
   laufen als der eingeloggte Caller; `X-Api-Key` wird vom Gateway ohnehin gestrippt.
4. **OpenAPI importieren**: Datei `docs/orchestrator-intake.openapi.json` aus dem Repo
   `marolikun/pagerunner` hochladen (die Spec-URL hinter dem Gateway ist nicht public —
   deshalb Datei-Upload, nicht URL; `servers` in der Spec = App-**Root** ohne `/api`,
   siehe Punkt 2) → „Validate and add tools"

**Re-Import nach Spec-Änderungen** (z. B. neue Query-Params): Connectors → PiPageRunner →
Edit → aktualisierte Spec erneut hochladen → „Validate and add tools". Danach stehen im
Chat auch die neuen Parameter (z. B. `screenshot=false` bei `get_pagerunner_result`).
5. Tools **`enqueue_pagerunner_job`** (Job in die Queue) und **`get_pagerunner_result`** (Result + Screenshot aus der Cloud lesen, `GET /api/intake/results/{job_id}`) erscheinen und sind aktiv. Fertig.

Danach im Chat (Le Chat/Vibe) dem Agenten den Connector geben — der Agent baut aus der
Nachricht das Job-JSON (Schema: `docs/contracts/job.schema.json`, Vorlage
`examples/job_mock_success.json`) und ruft `enqueue_pagerunner_job` auf. Der Pi pollt die
Queue und arbeitet den Job ab.

## Manueller Test des Tools (ohne Chat)

Im Studio-Connector-Debugger oder per `mistral_mcp_test_connector_http_call` mit Body:

```json
{
  "job_id": "chat-0001",
  "type": "form_submit",
  "url": "http://127.0.0.1:8765/index.html",
  "payload": { "...": "vollständiger Job laut docs/contracts/job.schema.json" }
}
```

`201 {"queued": "chat-0001"}` = in der Queue. `409` = job_id schon in der Queue.
`422` = C1 (Banking/Payment) oder payload.job_id != job_id.

## Pi-Sicht

```bash
sudo journalctl -u pagerunner -n 30 --no-pager
curl -s http://127.0.0.1:8080/health
```

Job erscheint als `GET /api/jobs/next → 200`, Result als `POST /api/results → 201`.

# Delta-/Gap-Analyse: Azure Playwright (Cloud) vs. PageRunner (Pi + MCP-Connector) — B-38

Stand: 2026-11-27. Reine Analyse — **keine Code-Änderung ohne PO-Entscheid**.
Quellen: Session-Messungen (B-39/B-43/B-36), Repo-Docs, öffentliche Microsoft-Dokumentation (Links in §5).

## 1. Kontext — die zwei Betriebsarten

- **Azure-Seite (Referenz dieser Session):** In der Azure-Sandbox lief ein Agent mit
  Playwright-MCP (`microsoft/playwright-mcp`, Accessibility-Tree-basiert) — der Browser lief in
  der Azure-Cloud, Egress über eine **Azure-Datacenter-IP**. Das produktseitige Äquivalent ist
  **Azure Playwright Workspaces** (Azure App Testing, GA) mit **Remote MCP Server**
  (`…api…` → `…mcp…/mcp`) und **Microsoft Foundry Browser Automation Tool (BAT, GA)**: managed
  cloud browsers, Auth via Microsoft Entra ID oder Workspace-Access-Token (`x-api-key`-Header),
  **Key-Vault-Credential-Injection server-seitig und domain-scoped**, Browser Activity Log +
  Live View im Azure-Portal, bis zu 50 parallele Sessions, Pay-per-Minute (~$0.01/min laut
  Community-Berichten), Reports 90 Tage, CDP-Zugang möglich. Hinweis: das ältere „Microsoft
  Playwright Testing" wird am 2026-03-08 eingestellt → Workspaces ist der Nachfolger.
- **PageRunner-Seite (dieses Repo):** Pi 5 im Heimnetz, **outbound-only** (nur `sshd :22` inbound,
  key-only; wayvnc loopback-only; Health-Endpunkt `127.0.0.1:8080`). Chromium headful unter
  Xvfb mit **persistentem lokalen Profil**, Egress = **Home-IP**. Lokaler verschlüsselter Vault
  (Fernet/AES-GCM, Key `0600`; TPM2-Sealing = B-23). Stage-C-Policy im Inbound-Validator **auf
  dem Pi** (C1 Banking/Payment immer hart blockiert; C2 Login opt-in + `PAGE_RUNNER_ALLOWED_HOSTS`).
  Queue = Mistral Orchestrator-App (`pagerunner-orchestrator`), Anbindung = Studio
  HTTP-Connector `PiPageRunner` → Orchestrator → Queue → Pi-Poll. Gateway-Limits: 429 nach
  Burst (60-s-Fenster), Request-Timeout ≈ 15–20 s → Long-Poll `wait_s ≤ 10` (B-39) +
  stehende Polling-Regel A. Evidence: Screenshot + `extract`-Artexte als Artefakte auf dem Pi
  (`0600`), Logs via journald.

## 2. Vergleichsmatrix

| Dimension | Azure Playwright Workspaces / BAT (Cloud) | PageRunner (Pi + MCP-Connector) | Bewertung für unseren Use Case |
| --- | --- | --- | --- |
| Anbindung | Remote-MCP-Endpoint, agent-seitig angebunden (Copilot CLI, Foundry, VS Code) | Studio-HTTP-Connector → Orchestrator-App → Queue → Pi (outbound poll) | PageRunner: Gateway-429 + ~15–20 s Cut (gemessen, B-39) → `wait_s`-Long-Poll gelöst |
| Ausführung | Managed cloud browser, skalierbar (bis 50 parallel), mehrere OS/Browser, kein lokales Setup | Lokaler Chromium headful/Xvfb, **1 Job zur Zeit** (B-22 offen), persistent profile | Azure bei Parallelität überlegen; Pi bei Persistenz |
| Latenz & Timeouts | MCP-Tool-Calls, Session-API | Job-Queue + Watchdog (`timeout_s` + 30 s Hard-Kill), Step-Timeouts, Fail-fast (B-42), Long-Poll (B-39) | Vergleichbar; Pi hat hartes Per-Job-Limit |
| Profil-Persistenz | Cloud-Sessions; persistent profiles je nach Angebot begrenzt | **Persistentes lokales Profil** `<profile_dir>/chromium` — Consent/Logins bleiben erhalten (live: welt.de-Consent nach erstem Klick persistiert, B-43-Verify) | **PageRunner klar im Vorteil** |
| Egress-IP / Reputation | Datacenter-IP → von Bot-Walls eher erkannt | **Home-IP** → bessere Reputation (live: welt.de ohne Block nach Cooldown) | **PageRunner im Vorteil** bei WAF-Seiten |
| Secrets | Key Vault; BAT löst server-seitig auf, **domain-scoped**, Rotation automatisch | Lokaler Vault (Fernet, Key `0600`); Jobs/Chat tragen nur Ref-Namen; Masking in Screenshots; Audit-Log nur Ref+Timestamp; TPM2 = B-23 | Beide gut; Domain-Scoping pro Credential fehlt bei uns (Gap G3) |
| Stage-C-Policy | Domain-Allowlist im Key Vault / BAT | Validator **auf dem Pi**: C1 immer hart blockiert, C2 opt-in + Host-Allowlist; Cloud sieht nie Klarwerte | PageRunner: Policy lokal erzwingbar |
| Inbound-Netz / Angriffsfläche | Öffentlicher MCP-Endpoint (Entra/Token geschützt) | **Pi outbound-only**; Health loopback; keine eingehenden Verbindungen zum Runner | **PageRunner im Vorteil** |
| LAN-Reichweite | Kein Zugriff auf Heimnetz (192.168.x) | Loopback/private HTTP erlaubt → Router-/Geräte-UIs im LAN erreichbar (C2-Use-Case) | **PageRunner einzige Option** fürs LAN |
| Betrieb / Kosten | Azure-Subscription + Pay-per-Minute Browser-Zeit + Portal-Ops | Pi-Strom + Mistral-App-Hosting; Updates via `tools/update-pagerunner.sh` | PageRunner günstiger bei Dauerbetrieb |
| Logs / Evidence / Observability | Browser Activity Log, Live View, Traces, Reports 90 Tage im Portal | journald + Artefakt-Dir (0600), Results in Cloud-Queue via Connector lesbar; Retention operator-seitig (Runbook) | Azure komfortabler; Pi datensparsamer (Gap G1/G2) |
| Bot-Detection | Datacenter-IP + erkannte Automation → häufiger Stage B | Headful Chromium + persistentes Profil + menschenähnliches Timing + Home-IP; zeit.de/welt.de teils erkannt (B-36) — nie loopen | PageRunner besser, aber nicht immun |
| Warte-Mechanik | MCP-Calls blockieren agent-seitig | `wait_s`-Long-Poll ≤ 10 s + Polling-Regel A (B-39) | Gelöst auf beiden Seiten |
| Datenschutz / Artefakte | Artefakte in Azure-Storage/Region der Workspace | Artefakte **nur auf dem Pi** (`0600`); Cloud bekommt Result-JSON + Screenshot auf Readback | **PageRunner im Vorteil** |

## 3. Gap-Liste (mit Aufwand S/M/L) — PageRunner-Seite

| # | Gap | Aufwand | Bemerkung |
| --- | --- | --- | --- |
| G1 | Evidence-Retention automatisieren (Artefakte rotieren/löschen nach N Tagen) — Azure hat 90 Tage im Portal, wir operator-seitig | S | Runbook + systemd-Timer/cron |
| G2 | Job-History-Readback (kompakte Liste vergangener Jobs + Status aus dem Orchestrator, analog „Browser activity log") | M | Orchestrator-seitig: List-Endpoint + Connector-Tool |
| G3 | Domain-Scoping pro `credential_ref` (Key-Vault-Äquivalent: Credential darf nur für definierte Hosts aufgelöst werden) | M | Credential-Store + Validator; heute nur globale Host-Allowlist |
| G4 | Concurrency > 1 (B-22) — Azure: bis 50 parallel | L | Isolierte Browser-Contexts |
| G5 | TPM2-Sealing des Vault-Keys (B-23) — Azure-Äquivalent: HSM/hardware-backed | M | Pi braucht TPM-HAT |
| G6 | Backup/Sync des persistenten Chromium-Profils (Verlust = Consent/Logins weg) | S/M | z. B. regelmäßiges verschlüsseltes Backup |
| G7 | Gateway-Rate-Limits (429) | — | **kein Gap mehr**: B-39 (`wait_s` + Regel A) |

**Risiken auf Azure-Seite** (warum PageRunner-first sinnvoll bleibt): Kosten pro Minute bei
Dauerbetrieb; Datacenter-IP triggert Bot-Walls häufiger; kein LAN-Zugriff; Access-Token im
`x-api-key`-Header muss geschützt werden.

## 4. Empfehlung / Routing-Regel (bereits gelebt in dieser Session)

- **PageRunner first** für: Heimnetz/LAN-Ziele, Home-IP-Reputation, Secrets lokal, outbound-only.
- **Azure (Workspaces/BAT) nur auf Anfrage** für: cloud-native Agent-Tasks, parallele Testläufe,
  wenn Datacenter-IP egal ist.
- Nächste Schritte: PO entscheidet, welche Gaps (G1–G6) als eigene Backlog-Items aufgenommen
  werden. **Keine Code-Änderung ohne PO-Entscheid.**

## 5. Quellen (Stand 2026-11-27)

- Microsoft Learn: [What is Playwright Workspaces](https://learn.microsoft.com/en-us/azure/app-testing/playwright-workspaces/overview-what-is-microsoft-playwright-workspaces),
  [Remote MCP server](https://learn.microsoft.com/en-us/azure/app-testing/playwright-cloud-browsers/how-to-playwright-workspaces-remote-mcp),
  [Foundry Browser Automation Tool + Key Vault](https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/browser-automation),
  [Microsoft Playwright Testing](https://azure.microsoft.com/en-us/products/playwright-testing)
- TechCommunity: „Announcing the Playwright Workspaces Remote MCP Server for Agentic Browser Automation"
- GitHub: `microsoft/playwright-mcp` (OSS MCP server); `microsoft/playwright-testing-service` README (Retirement 2026-03-08 → Workspaces)
- Session-Evidenz: B-39 (429/60 s/~15–20 s Cut, `wait_s`), B-43-Live-Verify (Consent-Persistenz), B-36 (zeit.de/welt.de WAF), `docs/runbook.md` (Pi outbound-only, sshd :22 key-only, wayvnc loopback)

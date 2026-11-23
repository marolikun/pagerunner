# Roadmap — fachlich lesbar

Technische Details und die genaue Aufgabenliste liegen in [backlog.md](backlog.md),
die Architektur in [architecture.md](architecture.md). Dieses Dokument ist die
Business-Sicht: Was ist der Plan, in welcher Reihenfolge, und warum?

## Was ist PageRunner in einem Satz?

Ein persönlicher Browser-Assistent: Du sagst (per Chat, E-Mail, Slack), was im Web
erledigt werden soll — der Raspberry Pi in deinem Heimnetzwerk führt es mit einem
echten Browser aus (Formulare ausfüllen, auf freigegebenen Seiten einloggen) und meldet
das Ergebnis mit Screenshot zurück. Das Gerät ist von außen nicht erreichbar (nur
ausgehende Verbindungen); Zugangsdaten liegen verschlüsselt nur auf dem Pi.

## Bereits fertig

| Meilenstein | Nutzen |
| --- | --- |
| Lauffähiger Runner (MVP-1) mit Verträgen, Tests und grüner CI bei jedem Stand | Saubere, prüfbare Basis — ein fremder Prüfer versteht das Repo von allein |
| Ergebnisse gehen nie verloren (Outbox) + Doppelausführung verhindert | Auch bei Netzwerk-Ausfall ist jedes Ergebnis dokumentiert |
| Login auf freigegebenen Seiten (verschlüsselter lokaler Tresor, Passwort maskiert in Screenshots) | Auch Seiten mit Anmeldung gehen — ohne dass Passwörter die Cloud oder Logs sehen |
| Doku-Set für Betrieb & Sicherheit (Runbook, SECURITY.md, CONTRIBUTING.md) | Betrieb auf dem Pi ist Schritt-für-Schritt documented |

## Nächste Schritte (priorisiert)

| # | Thema | Warum (Nutzen) | Wann |
| --- | --- | --- | --- |
| 1 | **Pi in Betrieb genommen** ✅ (installiert, lauffähig) | Läuft bereits; Abnahmetests nach Runbook werden noch einzeln bestätigt | erledigt |
| 2 | **Anbindung an die Mistral-Cloud** (Job-Queue) | ✅ erledigt — App `pagerunner-orchestrator` deployed, Pi pollt live, Chat-Intake via Connector funktioniert (PR #22–#29) | erledigt |
| 2b | **Phase 3: Webhook-Intake** (Slack/E-Mail → Studio-Trigger → Agent mit PiPageRunner-Connector → `POST /api/intake/jobs`) | Jobs kommen ohne manuelles Enqueue auf den Pi; Doku + Prompt-Template: [webhook-intake.md](webhook-intake.md) | als Nächstes (T5) |
| 3 | **Watchdog: hartes Zeitlimit pro Job** | Ein hängender Job blockiert den Pi nie dauerhaft | nächster Sprint |
| 3 | **Weitere Formularfelder** (Auswahllisten, Radio, Datum) | Deckt die gängigsten echten Formulare ab | nächster Sprint |
| 4 | **Eigene Job-Typen** (Monitoring „hat sich was geändert?", Petitionen mit mehreren Schritten) | Der Assistent wird allgemein useful statt nur eine Form | danach |
| 5 | **Mehrere Jobs parallel** | Schnellere Abarbeitung von Warteschlangen | danach |
| 6 | **Schlüssel zusätzlich an die Hardware binden (TPM)** | Selbst wer die SD-Karte klaut, kann den Tresor nicht öffnen | danach (braucht TPM-HAT) |
| 7 | **Repo öffentlich machen** | Community kann prüfen & mitmachen; Secret Scanning dann kostenlos aktiv | wenn du bereit bist |

## Wie wir priorisieren (Regel in Klartext)

- **P0:** Ohne das ist das System nicht vertrauenswürdig oder nicht betreibbar.
- **P1:** Nächster Meilenstein — macht den Assistenten im Alltag brauchbar.
- **P2:** Danach — Komfort, Reichweite, Härtung.
- **P3:** Ideen/parked.
- **Nie verhandelbar:** Sicherheit — Banking/Zahlungen bleiben immer gesperrt,
  Zugangsdaten verlassen niemals unverschlüsselt den Pi.

## Was wir bewusst nicht bauen (Non-Goals)

- Keine Banking-/Zahlungs-Automatisierung.
- Keine öffentliche Erreichbarkeit des Pi (keine eingehenden Ports).
- Kein autonomes Surfen ohne definierten Auftrag.

# Incident-Analyse 2026-11-28: Ein-User-Sperre am Switch 192.168.0.17 nach Login-Job

Fehleranalyse auf Basis von Live-Tests gegen die deployte PageRunner-Instanz (Pi 5,
systemd) am 27./28.11.2026 über den Connector `PiPageRunner`. Ziel: Ursachenanalyse
und Backlog-Vorschläge (B-51..B-56 in [backlog.md](backlog.md)) rund um C2-Login-Jobs
und Session-Hygiene.

## 1. Referenz: funktionierender Stand (27.11.)

Der C2-Login-Job `lan-login-0010` (type `browse`, auth-Block) lief erfolgreich durch:
`status success`, `final_url http://192.168.0.17/`, Laufzeit 14 s. Das Gerät ist ein
Passwort-Only-Login (kein Nutzernamen-Feld; Workaround: `username_selector` auf das
Passwort-Feld zeigen lassen — siehe B-52). Der Text-Extract direkt nach dem Login
lieferte **0 Zeichen** (JS-Aufbau kommt zu spät — siehe B-53).

## 2. Fehlerbild am 28.11. (~05:20 UTC): Device blockiert sich selbst

Chronologie der Jobs am 28.11. (alle Lesezugriffe bzw. Login-Versuche, keine
Konfigurationsänderung):

- `lan-port-0001`: Login schlägt fehl mit `selector_not_found`
  (`login selector not found: input[name=password]`) — das Login-Formular wird nicht
  mehr ausgeliefert.
- `lan-port-0002`/`0003`: Root-URL liefert nur noch eine Message-Seite, Text-Extract
  0 Zeichen, HTML-Extract exakt:

  ```html
  <head>
  <title>Message</title>
  </head>

  <body>
  <script type="text/javascript">alert("If a user is logged in already, other users will not be able to access the webpage.");</script>

  </body>
  ```

- `lan-port-0004`: `/index.htm` zeigt dieselbe Message-Seite — die Sperre gilt
  seitenweit.
- `lan-port-0005`: `/logoff.htm` ebenfalls blockiert — ein Logout ist über die
  Web-URL nicht mehr erreichbar; die Ein-User-Sperre lässt sich von außen nicht mehr
  auflösen (nur Geräte-Timeout oder Neustart).

## 3. Ursachenanalyse

**Aufgeklärt (28.11., Operator):** Die blockierende Session war die eigene, noch aktive
iPad-Browsersession des Operators am Switch-UI. Kein PageRunner-Fehler im engeren Sinn,
aber das Szenario bleibt relevant: Jede Session (auch eine manuelle) blockiert alle
Jobs, und der Runner kann zwischen „Selector kaputt" und „Gerät blockiert" bisher nicht
unterscheiden (siehe B-56).

**Hypothese (weiterhin relevant als Risikoszenario, unbewiesen):** Der Login-Job
`lan-login-0010` (27.11., 23:41 UTC) hat sich am Gerät angemeldet. PageRunner beendet
den Browser nach dem Job (Job-Ende bzw. Watchdog-Kill bei früheren Jobs), **ohne** ein
Geräte-Logout aufzurufen. Das Gerät hält die Admin-Session offen (Ein-User-Modell,
vermutlich GoAhead-Webserver auf einem Manageable Switch, Ref `switch_17`). Das
persistente Runner-Profil speichert zusätzlich den Session-Cookie. Am 28.11. wäre die
Session damit immer noch belegt, jeder neue Job bekäme die Blockier-Seite, sogar
`/logoff.htm` wäre hinter der Sperre nicht erreichbar.

**Offene Punkte (unbewiesen):** Das Session-Timeout des Geräts ist unbekannt; ob eine
Runner-Session dieselbe Blockade erzeugen kann, ist unausprobiert, aber nach dem
Stand (kein Logout nach Job-Ende/Watchdog-Kill) anzunehmen. Ein manueller Test auf dem
Gerät bestätigt die Sperre in 10 Sekunden (iPad-Browser öffnen, gleiche Message-Seite).

## 4. Reproduktion

1. Voraussetzung: Gerät mit Ein-User-Web-UI (hier: Switch 192.168.0.17,
   Passwort-Only-Login, Ref `switch_17` im Credential-Store auf dem Pi).
2. C2-Login-Job mit auth-Block ausführen → `success`.
3. Ohne Logout: zweiten identischen Login-Job starten → nach B-51 erwartetes neues
   Verhalten: Login-Formular erreichbar; aktuell reproduzierbar: `login selector not
   found`, danach liefert jede URL die Message-Seite mit dem „already logged in"-Alert.
4. Abhilfe heute nur Geräte-Neustart (Zeitpunkt der Analyse: Sperre aktiv seit
   mindestens 23:41 UTC am 27.11.).

## 5. Backlog-Vorschläge

Detailausführung siehe [backlog.md](backlog.md) B-51..B-56:

- **B-51 (Hauptpunkt, live aufgetreten):** Session-Hygiene nach auth-Jobs —
  konfigurierbarer `logout_url`/`logout_selector` im auth-Block (Erfolgs- und
  Kill-Pfad), optional `auth.isolate_session` (Session-Cookie aus dem persistenten
  Profil verwerfen), Ergebnisfeld `session_released: true/false/unknown`. Akzeptanz:
  nach einem Login-Job auf einem Ein-User-Gerät sieht ein zweiter Login-Job sofort
  wieder das Login-Formular.
- **B-52:** `username_selector` optional, wenn `password_selector` gesetzt ist
  (Passwort-Only-Login-Geräte sind üblich).
- **B-53:** Settle-Wait nach auth und/oder Retry bei 0-Zeichen-Extract (JS-Aufbau des
  Geräts kommt zu spät).
- **B-54:** `success: any_change`-Modus (Screenshot + final_url als Evidenz, Status
  `unknown_login_success`) bzw. dokumentierte zweistufige Prozedur
  (Login-Discovery → Follow-up-Job mit scharfem Kriterium), da
  `success_url_contains: "/"` ein trivial wahrer Platzhalter ist.
- **B-55:** Namensregeln `credential_ref` CLI vs. Job-Schema angleichen — das Schema
  fordert `^[A-Za-z0-9_-]+$` (Ref `192.168.0.17` wurde mit `string_pattern_mismatch`
  abgewiesen); prüfen, ob die CLI (`pagerunner credentials set`) Punkte zulässt, und
  identisches Pattern oder Normalisierung mit klarem Fehlerhinweis.
- **B-56:** Taxonomie differenzieren — bei fehlendem Login-Selektor plus Anzeichen
  einer aktiven Session (Message-Seite, „logged in"-Alert-Text) eigene Taxonomie
  `session_blocked` melden statt generischem `selector_not_found`.

Hinweis: B-51/B-52/B-54/B-55/B-56 berühren Job-/Result-Schema bzw. Fehler-Taxonomie —
die Contracts sind frozen, Änderungen brauchen einen koordinierten PR in `pagerunner`
**und** `pagerunner-orchestrator` (siehe AGENTS.md).

## 6. Kontext

- Instanz: produktiver systemd-Dienst auf Pi 5, loopback-only, Chromium headful unter
  Xvfb, persistentes Profil im Profile-Store.
- C2 freigeschaltet: `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true`,
  `PAGE_RUNNER_ALLOWED_HOSTS=*` (Beschluss vom 20.11.).
- Der Folgeauftrag (Port 5 unter Port Statistics deaktivieren) ist ausgesetzt, bis die
  Sperre gelöst ist (Geräte-Neustart durch den Operator oder Timeout). Login-Mechanik,
  Selektoren und Ref sind verifiziert und bereit.
- Routing-Konvention: PageRunner zuerst, Azure-Browser nur auf explizite Anfrage.

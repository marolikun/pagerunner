# Incident-Analyse 2026-11-28: „Port 5 am Switch deaktivieren" schlägt an zwei Runner-Grenzen fehl

Übergabedokument vom 28.11.2026, ~07:10 UTC. Getestet mit dem produktiven PageRunner auf
Pi 5 (deployter Stand 28.11.2026, main `227a2b6`) über den Connector `pipagerunner_0cc8`.
Backlog-Punkt: **B-57** (Feature F-08) in [backlog.md](backlog.md).

## 0. Ursprünglicher Prompt

> Logge dich in 192.168.0.17 ein und deaktiviere unter Port statistics den Port 5.

Klarstellung des Users (sinngemäß): In Port Statistics sind die Ports gelistet mit
Enable-/Disable-Schaltern — bei Port 5 den Slider auf deaktiviert schieben und das
Ergebnis per Screenshot zeigen.

## 1. Zielgerät und Zielseite (vollständig analysiert)

- **Gerät:** DrayTek VigorSwitch G1080 (SmartLite, 8 Ports), Firmware V1.05 (neuer als der
  Handbuchstand V1.04, der noch keine Port-Disable-Funktion kannte).
- **Login:** Passwort-Only auf `/`, Session liegt im persistenten PageRunner-Profil
  (`credential_ref: switch_17`), Login bereits aktiv.
- **UI-Aufbau:** Frameset `/` mit drei iframes: `top.html` (Banner), `left.html` (Menü),
  `main` (Content, initial `system.html`). `switch_data.js` definiert `var Max_Port = 8;`
  auf dem Parent-Dokument.
- **Port Statistics = `left.html`-Menüeintrag → `link.html`** (geladen in Frame `main`).

## 2. Exakte Ziel-Aktion (bis auf HTTP-Ebene reverse-engineered)

`link.html` rendert pro Port i (Anzeige i+1) einen Flip-Switch:

```html
<div class="flipsw" onclick="clickPortSet('port_set4')">
  <input name='flipsw4' id='port_set4' value=1 type='checkbox' class='flipsw-checkbox'>
```

- `clickPortSet(id)` toggelt die Checkbox; der Button `Apply` (`input.button`, type=button)
  ruft `port_state_set()` auf.
- `port_state_set()` ORt für jede **gecheckte** Checkbox das Bit `(1 << i)` in das
  Hidden-Feld `g_port_state` und submittet Form `port_set`.
- **Form `port_set`: `action="port_set.cgi"`, `method="post"`** (per `wait_for_selector`-
  Attribut-Orakel bestätigt: `[action*='port_set']` ✓, `[action*='state']` ✗,
  `[action*='link_type_set']` ✗, `[action='port_set.cgi']` ✓).
- Semantik: Checkbox checked = Port aktiv. Alle 8 Ports aktuell aktiv (`link_data.js`:
  `port_set = ['1'×8]`, nur Port 1 hat Link „Up" = Uplink!).
- **Zielwert für „Port 5 deaktiviert, Rest unverändert": `g_port_state = 0xEF = 239`**
  (Bits 0–3, 5–7 gesetzt, Bit 4 = Port 5 gelöscht).

**Wichtig für Test und Automatisierung:** Die Tabellenzeilen werden nur gerendert, wenn
`parent.Max_Port == portstatus.length` — standalone geladenes `link.html` zeigt nur den
Tabellenkopf, die Flip-Switches fehlen.

## 3. Was der Runner heute kann (Kernbefund)

| Schritt | nötig | Runner-Fähigkeit | Ergebnis |
|---|---|---|---|
| Port Statistics öffnen | Frame-Klick (Menü in `left.html`) | Overlay-Klicker durchsucht ALLE Frames, `cookie_banner_selector` frei wählbar | ✓ funktioniert (Hack: `cookie_banner_selector: "a[href='link.html']"` lädt `link.html` in Frame `main`) |
| Slider Port 5 umlegen | Frame-Klick (`div.flipsw` #5 in `main`) | Steps (`click`, `check`, `fill`, `press`, `wait_for_selector`, `extract`) laufen **nur im Hauptframe** (`page.locator`), kein Frame-Piercing (auch nicht `iframe >> ...`) | ✗ |
| Apply klicken | Frame-Klick (`input.button` in `main`) | dito; `form_submit._submit` klickt nur Hauptframe-Selektoren | ✗ |
| Alternativ: direkter POST an `port_set.cgi` mit `g_port_state=239` | Raw-POST oder JS-Eval | kein Job-Typ/Step dafür; GET wird mit **404** abgelehnt (Job `lan-port-0037`) | ✗ |

Der Overlay-Klicker feuert **genau einmal pro Job** (in `_accept_cookies`, vor den Steps),
die Aktion braucht aber **drei** Frame-Klicks in derselben Session (In-Page-State geht
zwischen Jobs verloren). Damit ist die Aufgabe mit dem damaligen Stand **strukturell nicht
lösbar**.

Bewusster Verzicht: kein blindes Ratungs-POST. Bei falscher Masken-Semantik bestünde das
Risiko, den Uplink (Port 1) stillzulegen und den Switch inkl. Web-UI unerreichbar zu
machen. Es wurde daher kein Konfigurations-POST abgesetzt; **am Switch wurde nichts
geändert** (GET-Test `port_set.cgi?g_port_state=239` → 404, keine Wirkung).

## 4. Zweiter, unabhängiger Befund: Screenshot-Base64 fehlt in Results (Regression?)

`get_pagerunner_result` lieferte seit dem damaligen deployten Stand **kein
`screenshot_base64`** mehr, obwohl `screenshot: true` (Default) gesetzt war:

- Frischer browse-Job (`lan-port-0038`, jpeg, 900x650): Key fehlt komplett.
- Frischer screenshot-Job (`live-nl-0010`, example.com, 480x300 q15): Key fehlt komplett.
- Alter, ehemals funktionierender Job (`live-rp-0001`, am 23.11. per `part`-Chunking
  abrufbar): ebenfalls ohne Base64.

Vermutung: Beim Aufräumen der Result-Größe („cloud queue/chat stay small", B-40/42-Umfeld)
wurde die Base64-Rückgabe ersatzlos gestrichen. **Damit ist die Bildausgabe im Chat
(Parts-Pipeline + Canvas) komplett tot** — ein Kern-Feature der bisherigen Nutzung. Zu
prüfen: War das beabsichtigt? Falls ja, braucht es einen dokumentierten Ersatz (z. B.
separater Artifact-Fetch-Endpoint mit Auth).

**Resolved 2026-11-29 (B-58, live verifiziert):** Weder entfernt noch Patch-Verlust — der
Readback-Code liegt im Orchestrator-Repo bei `e41f4e8` in der History (`8763620`/`733a4fc`/`c2da118`),
aber die laufende Production-Instanz servierte trotzdem das alte Verhalten. Ein frischer
CLI-Redeploy desselben Commits (2026-11-29 06:11 UTC) stellte ihn wieder her. Probe-Job
`b58-probe-0001` lieferte `screenshot_base64` + `screenshot_content_type` + `screenshot_parts=4`
inkl. `part`-Chunks — die Bildausgabe im Chat funktioniert wieder.

## 5. Weitere brauchbare Nebenerkenntnisse

- **`wait_for_selector` als Attribut-Orakel:** Da `extract` nur innerHTML (ohne open Tag)
  liefert, können Form-Actions etc. über `form[name=x][action*='...']`-Sonden boolesch
  ermittelt werden (ein Job pro Kandidat, ~15 s). Funktionierte zuverlässig.
- **`extract`-Preview-Cap (1500 Zeichen) verhindert das Lesen langer Seiten:**
  `link.html`/#main_bk hat 6137 Zeichen; der Datei-Offset fehlt, daher war der
  Seitenschwanz (Init-Script der Checkboxen) nicht lesbar. Vorschlag: `offset`-Parameter
  für `extract`.
- **`view-source:`-URLs werden vom Job-Schema abgelehnt** (`url_scheme`-Validation,
  Job `lan-port-0029`).
- **`_accept_cookies` ist ein eigenmächtig nutzbarer Frame-Click-Vektor** — für die
  Doku/Security-Einschätzung erwähnenswert (klickt beliebige Selektoren in beliebigen
  Frames einmal pro Job).
- `link_data.js` (portstatus/speed/port_set) und `statist_data.js` sind ungeschützt direkt
  abrufbar; `link.html` ebenfalls ohne aktive Session lesbar (Struktur), Aktionen brauchen
  Session.

## 6. Backlog-Vorschläge (priorisiert) — konsolidiert zu B-57

1. **Frame-fähige Steps:** Selector-Syntax wie `frame:main >> div.flipsw` oder optionaler
   Step-Parameter `frame` (Name/Index/URL-Substring), implementiert für `click`, `check`,
   `wait_for_selector`, `fill`, `extract`. Würde LAN-Geräte-UIs (iframe-Bauweisen sind dort
   Standard) vollständig automatisierbar machen.
2. **Ergebnis-Regression klären:** `screenshot_base64`/`part`-Chunking in
   `get_pagerunner_result` wiederherstellen oder Ersatz schaffen (siehe Abschnitt 4).
3. **`extract`-Offset** für Lesezugriff über die 1500-Zeichen-Grenze.
4. Optional: **Raw-POST-Step** (`method`, `body`, C-Guards analog form_submit) — würde
   Geräte wie diesen direkt per CGI bedienen.

## 7. Reproduktions-Jobs (alle am 28.11.2026, 06:00–06:09 UTC)

| Job | Zweck | Ergebnis |
|---|---|---|
| lan-port-0015 | GET /port_statistics.htm | 404 network_error |
| lan-port-0016 | extract-Schema-Fehler (`what: "text/html"` → muss `text`/`html` sein) | job_rejected (Schema-Info) |
| lan-port-0017 | Frameset-Struktur von `/` | success: top/left/main + srcs (left.html, system.html) |
| lan-port-0018/0019 | Menü extrahieren | left.html = alle Menü-URLs, „Port Statistics" = `link.html` |
| lan-port-0020-0027 | link.html-Analyse (Tabelle, flipsw-Checkboxen, Forms, port_state_set) | success, Quelle vollständig bis auf Preview-Cap |
| lan-port-0028 | link_data.js | portstatus/speed/port_set (alle Ports aktiv, Port 1 Up) |
| lan-port-0030-0035 | Attribut-Orakel für form action | → `port_set.cgi`, POST |
| lan-port-0036 | Overlay-Hack: Menü-Klick durch Frame + Screenshot | **success** (Port-Statistics-Seite geladen) |
| lan-port-0037 | GET port_set.cgi?g_port_state=239 | 404 → POST-only, keine Wirkung |
| lan-port-0038 | Kompakter Vorher-Screenshot (jpeg) | success auf dem Pi, aber Base64 fehlt im Result |
| live-nl-0010 | Kontrolltest Base64 (screenshot-Job) | Base64 fehlt ebenfalls → Regression bestätigt |

## 8. Sofort-Workaround für den User (bis B-57)

Manuelles Umlegen des Port-5-Sliders über das iPad (Sekunden). Der Web-UI-Weg ist
identisch mit dem, was der Runner tun würde; der Endpunkt (`port_set.cgi`,
`g_port_state=239`) ist jetzt dokumentiert und ließe sich später per CLI/curl am Pi
testen:

```bash
curl -X POST http://192.168.0.17/port_set.cgi -d "g_port_state=239" -b <session-cookie>
```

(nur am Pi / im LAN ausführen; Semantik „Bit gesetzt = Port aktiv" vor dem ersten Einsatz
über die Web-UI gegenprüfen.)

**Qualitäts-Selbsteinschätzung:** Analyse vollständig (Zielaktion bis HTTP-Ebene
verifiziert), keine Änderung am Produktivsystem, Restrisiko Semantik-Annahme ~3 %
(bewusst nicht getestet, da Fehlerfall Uplink-Verlust).

## 9. Live-Verifikation nach B-57 (2026-11-28, ~08:45 UTC)

Mit den Frame-Steps aus B-57 (PR #96) ist die Aufgabe am echten Switch durchgelaufen: Job `switch-port5-0003` (browse, auth `switch_17` password-only + `logout_url: /logoff.htm` + `isolate_session: true`) mit Steps: Menü-Klick `a[href='link.html']` in frame `left` → `wait_for_selector`/`click` auf `div.flipsw:has(#port_set4)` in frame `main` (die Checkbox selbst ist per CSS unsichtbar — sichtbarer Klick-Target ist das `div.flipsw`) → Apply `form[action='port_set.cgi'] input.button` in frame `main` → Reload → extract + screenshot.

Ergebnis: `status: success`, `session_released: "true"`, `final_url: http://192.168.0.17/logoff.htm`, Screenshot `artifacts/switch-port5-0003.png`; Verifikation im extract-Artefakt: `id="port_set4" value="0"`, alle anderen Ports `value="1"` (Uplink Port 1 unberührt). Port 5 ist damit deaktiviert — ohne Raw-POST, rein über die UI.

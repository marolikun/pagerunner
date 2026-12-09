# Anforderung B-37: Job-Typ `browse` — „komplexere Navigation" auf Webseiten

> **Status:** implementiert — Runner: Job-Typ `browse` + `steps` (`models/job.py`,
> `executor/steps/browse.py`, Contract `docs/contracts/job.schema.json` regeneriert, Tests);
> Orchestrator: Intake-Aliase `navigate`/`navigation` → `browse` ( koordinierter PR).
> Siehe Backlog B-37.

## Use-Cases (PO)

1. **Artikel finden und öffnen**: „Geh auf rp-online.de, Rubrik Krefeld / Ortsteil X,
   such einen Artikel zum Thema Y, öffne ihn, mach einen Screenshot." — also Navigation
   über mehrere Seiten inkl. Suche/Klicks bis zu einem Screenshot (oder bis ein
   Formular auftaucht → dann `form_submit`).
2. **LAN-Gerät konfigurieren**: „Logge dich auf meinem Router unter `<URL>` ein, stell
   X um, speichere." — Login auf einem Gerät im Heimnetz (z. B. Router) + Klick-Schritte
   in der Konfiguration.

## Prinzip (Invarianten bleiben)

- **Der Orchestrator bleibt intelligent, der Runner deterministisch.** Der Runner führt
  explizite Schritte aus und liefert Screenshots; die visuelle Analyse (Artikel gefunden?
  richtiges Menü?) macht der Orchestrator. **Kein LLM/Vision im Runner.**
- **Navigation ist iterativ**: Ein Job ist eine Etappe (z. B. `goto` → Klicks →
  `screenshot`). Der Orchestrator liest den Screenshot des Results und schickt den
  Folge-Job (nächster Klick). Das persistente Profil (Cookies/Session) bleibt über Jobs
  erhalten, dadurch „merkt" sich die Seite den Stand.
- **Werte verlassen den Pi nie**: Felder tragen nur `value_ref` (Vault-Lookup auf dem Pi),
  Login-Credentials nur `credential_ref` (verschlüsselter lokaler Store, siehe B-10).
- **Autonomie-Stufen bleiben**: C1 (Banking/Payment/Credential-Felder als Formularziel)
  wird in **jedem** Job-Typ am Inbound hart abgelehnt. C2 (Login) bleibt Opt-in:
  `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` + Host explizit in `PAGE_RUNNER_ALLOWED_HOSTS`
  (z. B. `fritz.box` bzw. die Router-IP) — perfekt passend für Use-Case 2.
- Outbound-only bleibt: auch der Router wird vom Pi aus **outbound** angesprochen.

## Job-Schema (Entwurf)

Neuer Typ `browse` (Intake-Aliase: `navigate`, `navigation`), Envelope wie heute
(`job_id`, `type`, `url`, `timeout_s`), plus:

```json
{
  "job_id": "rp-artikel-0001",
  "type": "browse",
  "url": "https://www.rp-online.de/krefeld/",
  "steps": [
    {"action": "goto", "url": "https://www.rp-online.de/krefeld/"},
    {"action": "click", "selector": "a[href*='ortssteil-x']"},
    {"action": "fill", "selector": "#search", "value_ref": "search_term"},
    {"action": "click", "selector": "#search-submit"},
    {"action": "wait_for_selector", "selector": ".article-list"},
    {"action": "click", "selector": ".article-list article:first-child a"},
    {"action": "wait_for_text", "text": "Krefeld"},
    {"action": "screenshot"}
  ],
  "timeout_s": 120
}
```

Step-Aktionen: `goto` (url), `click`, `fill` (selector + `value_ref`), `check`,
`wait_for_selector`, `wait_for_text`, `scroll`, `screenshot`, `press` (key),
`extract` (B-40: DOM/Text-Readback, s. u.).

### Step `extract` (B-40) — Seite lesen ohne Screenshot

```json
{"action": "extract", "what": "text", "max_chars": 20000, "selector": "#main"}
```

- `what`: `"text"` (sichtbarer Text, `inner_text`) oder `"html"` (`content`/`inner_html`); Pflichtfeld.
- `selector` optional: ohne = ganze Seite, mit = nur dieser Subtree. Darf **kein `value_ref`** tragen (Read-only).
- `max_chars` (1–200000, default 20000): clamped den Inhalt.
- `offset` (nur `extract`, default 0): liest ab diesem Zeichen — für Seiten, deren relevanter
  Teil jenseits der 1500-Zeichen-Preview liegt (B-57).
- `frame` (B-57/F-08, nur `click`/`check`/`fill`/`wait_for_selector`/`wait_for_text`/`scroll`/`extract`):
  Ziel-Frame für Geräte-UIs mit Frameset/iframes (z. B. manageable Switches mit
  `top`/`left`/`main`). Angabe als Frame-Name (`"main"`), numerischer Index (`"2"`) oder
  URL-Substring (`"link.html"`); ohne = Hauptframe. Damit sind mehrere Frame-Klicks in
  **einer** Job-Session möglich (Menü-Klick in `left`, Slider+Apply in `main`).
- Ablage: voller (geclampter) Inhalt landet als `artifacts/<job_id>.extract.txt` auf dem Pi
  (per SFTP holbar, wie Screenshots); das Result enthält pro Step nur
  `details.extracts[]` mit `step`, `what`, `selector`, `chars`, `full_chars`, `truncated`,
  `path` und einer `preview` (max 1500 Zeichen) — Queue/Chat bleiben klein.
- Nutzen: vage Anweisungen („such das Registrierungsformular“) — der Agent liest Seiten-Text
  statt nur Screenshots und kann Selektoren (`css=`/`label=`/`text=`/`role=`) gezielt wählen.

### Step `post` (B-59) — Raw-Request für CGI-Geräte (z. B. `port_set.cgi`)

```json
{"action": "post", "url": "/port_set.cgi?g_port_state=0xEF", "method": "POST",
 "body": "g_port_state=0xEF", "expect_status": 200, "expect_text": "ok"}
```

- `url` (Pflicht): Ziel-Endpunkt; relativ wird gegen die aktuelle Seite aufgelöst. Bekommt
  **dieselben Stage-C-Guards wie `goto`** (Validator): C1 (banking/payment) immer nein,
  plain `http://` nur für Loopback/private Hosts.
- `method`: `POST` (default) | `PUT` | `PATCH`. `body`: literal String (max 64 KB) —
  **kein `value_ref`** (Modell lehnt ab): Credentials fahren über die Session-Cookie des
  `auth`-Blocks, nie eingebettet im Job (Jobs laufen durch die Cloud-Queue).
- `content_type` (default `application/x-www-form-urlencoded`).
- Der Request läuft über den Browser-Context (`context.request`) — Session-Cookies des
  Logins sind inklusive. `timeout_s` des Steps begrenzt den Request.
- Verifikation: `expect_status` (exakte Übereinstimmung) oder ohne Angabe „2xx/3xx ok“;
  `expect_text` muss im Response-Body vorkommen. Verstöße → `page_structure_changed`,
  HTTP ≥ 400 (ohne expect_status) → `network_error`, Request-Fehler → `network_error`.
- Bot-Wall-Scan nach **jedem** Step (B-36) greift auch hier — nie gegen Bot-Erkennung loopen.
- Read-back wie `extract`: voller (geclampter) Response-Body landet als
  `artifacts/<job_id>.extract.txt` (0600, per Retention B-44 erfasst); das Result enthält
  `details.extracts[]` mit `what: "post"`, `method`, `url` **ohne Query-String** (Anti-Leak,
  wie `final_url`), `status`, `chars`, `path`, `preview` (max 1500 Zeichen).

Optionaler `auth`-Block exakt wie heute bei Login-Jobs (B-10): `credential_ref`,
`username_selector`, `password_selector`, `submit_selector`, `success_text` /
`success_url_contains`, `mask_selectors` — nur bei C2-Opt-in, sonst `job_rejected`.
Erweiterungen (B-51..B-56, F-02):

- `username_selector` **optional** (B-52): bei Passwort-Only-Login (z. B. manageable
  Switches) weglassen — es wird nur das Passwortfeld gefüllt.
- `success_any_change: true` (B-54): Erfolg = „Seite hat sich nach dem Submit geändert“
  (URL oder Inhalt) — für Erst-Logins, wenn die Nach-Login-Seite noch nicht bekannt ist.
  Erfüllt die Pflicht für ein Success-Signal statt `success_text`/`success_url_contains`.
- `logout_url` / `logout_selector` (B-51): nach dem Job (Erfolg **und** Fehler, sowie
  best-effort vor dem Watchdog-Kill) Geräte-Session freigeben — wichtig bei Ein-User-Geräten
  (sonst liefert das Gerät danach nur noch die „already logged in“-Message-Seite, und sogar
  `/logoff.htm` ist dann nicht erreichbar). Ergebnis im Result: `session_released`
  (`"true"`/`"false"`/`"unknown"`).
- `isolate_session: true` (B-51): löscht nach dem Job die Cookies des Job-Hosts aus dem
  persistenten Profil, damit Profil-Reste ein Ein-User-Gerät nicht blockieren.
- Nach dem Login kurzer Settle-Wait (B-53); ein `extract`-Step mit 0 Zeichen Text liest
  nach kurzer Pause einmal erneut (JS-aufgebautes Gerät).
- Fehlender Login-Selektor + „already logged in“-Marker auf der Seite → Taxonomie
  `session_blocked` (B-56) statt generischem `selector_not_found`.

Router/Switch-Beispiel (Auszug, Passwort-Only + Session-Hygiene):

```json
{
  "job_id": "switch-port-0001",
  "type": "browse",
  "url": "http://192.168.0.17",
  "auth": {
    "credential_ref": "switch_17",
    "password_selector": "input[name=password]",
    "submit_selector": "input.button",
    "success_url_contains": "/",
    "logout_url": "/logoff.htm",
    "isolate_session": true,
    "mask_selectors": ["input[type=password]"]
  },
  "steps": [
    {"action": "extract", "what": "text", "max_chars": 3000},
    {"action": "screenshot"}
  ],
  "timeout_s": 90
}
```

Switch/Frameset-Beispiel (DrayTek VigorSwitch, F-08 — Port Statistics in Frame `main`):

```json
{
  "job_id": "switch-port-0002",
  "type": "browse",
  "url": "http://192.168.0.17",
  "auth": {
    "credential_ref": "switch_17",
    "password_selector": "input[name=password]",
    "submit_selector": "input.button",
    "success_url_contains": "/",
    "logout_url": "/logoff.htm",
    "isolate_session": true,
    "mask_selectors": ["input[type=password]"]
  },
  "steps": [
    {"action": "click", "selector": "a[href='link.html']", "frame": "left"},
    {"action": "wait_for_selector", "selector": "#port_set4", "frame": "main"},
    {"action": "click", "selector": "div.flipsw:has(#port_set4)", "frame": "main"},
    {"action": "click", "selector": "input.button", "frame": "main"},
    {"action": "extract", "what": "text", "frame": "main", "max_chars": 2000},
    {"action": "screenshot"}
  ],
  "timeout_s": 90
}
```

Router-Beispiel (Auszug):

```json
{
  "job_id": "router-wlan-0001",
  "type": "browse",
  "url": "http://fritz.box",
  "auth": {
    "credential_ref": "router_admin",
    "username_selector": "#username",
    "password_selector": "#password",
    "submit_selector": "#login-submit",
    "success_url_contains": "home.lua",
    "mask_selectors": ["#password"]
  },
  "steps": [
    {"action": "click", "selector": "a[href*='wlan']"},
    {"action": "fill", "selector": "#wlan-ssid", "value_ref": "wlan_ssid"},
    {"action": "click", "selector": "#save"},
    {"action": "wait_for_text", "text": "Übernommen"},
    {"action": "screenshot"}
  ],
  "timeout_s": 120
}
```

## Verhalten im Runner

- Vor Schritt 1: Cookie-/Overlay-Banner auto-accept (Bibliothek aus B-32), wie heute.
- Zwischen den Schritten menschenähnliches Timing (0,3–1,5 s + Scrollen), wie heute.
- **Selektor-Auflösung robust (B-41):** Schritte lösen auf das erste *sichtbare* Match auf
  (`filter(visible=True).first`) — Mehrfachtreffer (z. B. `text=Anmelden`) schlagen nicht
  als strict-mode-Fehler fehl. `click`/`check` tragen einen expliziten Actionability-Timeout
  (`step.timeout_s`); ein von einem Overlay verdecktes Element schlägt damit schnell mit
  `page_structure_changed` fehl („not actionable") statt generisch zu hängen.
- **Jeder Schritt wird verifiziert** (Selektor sichtbar, Text sichtbar, URL matcht,
  Feldinhalt nach `fill`); ohne Verifikation gilt der Schritt als fehlgeschlagen.
- Ende des Jobs: immer Screenshot als Evidence (bestehendes Result-Schema:
  `status`, `final_url`, `screenshot` — erweitert um optionales `details`
  für `extract`-Readbacks (B-40); `screenshot_selector` (B-35: Evidence-Screenshot wird auf das erste sichtbare Element geclippt, `full_page` greift dann nicht; ist das Element nicht sichtbar, Fallback auf den normalen Seiten-Screenshot); B-50 L1: `record_video: true` zeichnet zusätzlich ein Job-Video (`artifacts/<job_id>.webm`, 0600, Pfad in `Result.video`) — z. B. um Abläufe nachträglich anzusehen.
- Fehler-Taxonomie wie gehabt: `selector_not_found` / `page_structure_changed` → Abbruch
  + Screenshot; `bot_detection` / unlösbares Captcha → `stage_b_required`; `timeout` →
  1 konfigurierter Retry, dann melden; `network_error` → Retry mit Backoff.

## Akzeptanzkriterien

1. mocksite um eine Kette `index → krefeld → artikel` erweitern; Browse-Job gegen
   mocksite läuft komplett durch → `success` + Screenshot des Artikels.
2. Kaputter Selektor in Schritt 3 → sauberes `selector_not_found` mit Screenshot, kein
   Crash.
3. Browse-Job mit `auth` gegen Mock-Login (B-10-Fixtures) → `success`, Passwort im
   Screenshot maskiert.
4. Browse-Job mit C1-Ziel (Banking/Payment) → `job_rejected` am Inbound, **kein**
   Browserstart; C2 ohne `PAGE_RUNNER_ALLOW_LOGIN_JOBS=true` ebenso abgelehnt.
5. Captcha-Gate auf der Mock-Seite → `stage_b_required` innerhalb des Job-Timeouts.
6. Intake-Alias `navigate`/`navigation` wird im Orchestrator normalisiert (koordinierter
   PR in beiden Repos — Contracts sind laut AGENTS.md frozen).
7. Unit- + Contract-Tests grün, ruff/black/mypy clean, CI grün.

## Nicht-Ziele

Kein autonomes Entscheiden im Runner (keine Seitensuche „nach Thema" ohne explizite
Schritte — das bleibt Orchestrator + Screenshot), kein Scraping/Massenbetrieb, keine
Einzelwert-Overrides im Job, keine Endlosschleifen gegen Bot-Erkennung.

## Umsetzungshinweis

Geringer Aufwand: Der Executor hat die Schritte (fill/click/captcha/wait) bereits;
`browse` ist im Kern eine wiederholbare Step-Liste + Verifikation + Screenshot am Ende.
Contract-Änderung (neuer `type` + `steps`) betrifft `docs/contracts/job.schema.json` und
muss mit dem Orchestrator-Repo koordiniert werden.

## B-62: `form_submit`-Erfolgserkennung als OR-Kette + Idempotenz-Guard (campact-Feedback 2026-11-30)

**Neu im Job-Schema:** `success_any_change: bool` und `skip_if_text_visible: str` (beide optional, Contract regeneriert).

- **OR-Kette statt AND:** Erfolg, wenn `success_url_contains` in der URL **oder** `success_text` sichtbar **oder** (`success_any_change`) sich URL/DOM nach dem Submit geändert hat. Alle Kriterien teilen **einen** `timeout_s`-Deadline (vorher: jedes Kriterium bekam den vollen Timeout sequentiell — ein falsches Literal kostete 300 s und erzeugte Retry-Loops mit Doppel-Submits).
- **Idempotenz-Guard:** `skip_if_text_visible` — wenn der Text vor dem Submit schon sichtbar ist (Bestätigung einer früheren Runde), bricht der Job mit Taxonomie `already_submitted` ab statt erneut zu submitten.
- **Klärung „musste doppelt angegeben werden“:** Hat ein Job einen `auth`-Block, braucht **der auth-Block sein eigenes** Success-Signal (`success_text`/`success_url_contains`/`success_any_change` *innerhalb* von `auth`) — zusätzlich zum form-level Signal des Jobs. Die Validierungsfehler sagen das jetzt explizit. `steps` in einem `form_submit`-Job → klarer Fehler: `use type "browse"`.
- **Test-Fixture:** `mocksite/petition.html` → `petition_done.html` („Jetzt fehlt nur noch ein Klick“, kein „Vielen Dank“-Literal) + Smoke-Tests (any_change success, url_contains success, guard → `already_submitted`).

## B-36: Bot-Wall- / Captcha-Erkennung (früh, sauber, nie loopen)

Motiv: Referenzfall `campact-verbrenner-0041` (2026-11-30) — nach dem Submit erschien ein
Friendly-Captcha-Frame (`https://eu.frcapi.com/api/v2/captcha/widget?origin=…`) und der Job
starb mit irreführendem `selector_not_found` im Captcha-Frame. zeit.de erkennt die
Automatisierung ebenfalls als Bot-Wall.

**Verhalten (alle Job-Typen):** Nach der Navigation, nach Login, nach dem Cookie-Banner und
nach **jedem** Browse-Step scannt der Runner die Seite (`executor/botwalls.py`):

- **Frame-URLs:** jeder Frame, dessen URL ein Captcha-/Challenge-Muster enthält
  (Built-ins: `frcapi.com`, `hcaptcha.com`, `google.com/recaptcha`, `challenges.cloudflare.com`,
  `datadome.co`, `arkoselabs.com`, `perimeterx.`, `kasada.io`, `/captcha/widget`, `/captcha/`)
  → Abbruch mit Taxonomie **`captcha_unsolvable`**.
- **Sichtbarer Text** (Hauptframe + alle Frames): Bot-Wall-Phrasen („checking your browser“,
  „verify you are human“, „unusual traffic“, „attention required“, …) → Abbruch mit
  **`bot_detection`**.

Beide Fehler tragen `details.bot_wall = {kind, pattern, location, context}` (was hat wo
angeschlagen) und der Evidence-Screenshot wird wie gehabt mitgeliefert (B-42: gedeckelt).

**Regel für Agenten/Orchestrator: nie retrys gegen `bot_detection`/`captcha_unsolvable`** —
sofort stoppen und an den Menschen melden (Stage B). Das ist in `docs/agent-task-loop.md`
als stehende Regel hinterlegt.

**Pattern-Datei:** `data/bot_wall_patterns.txt` (Repo, auf dem Pi `/opt/pagerunner/data/…`),
Format `url: <substring>` / `text: <substring>` (case-insensitive), `# `-Kommentare.
Override: `PAGE_RUNNER_BOT_WALL_PATTERNS_FILE` in `/etc/pagerunner/env`. Anders als die
Overlay-Bibliothek ist die Datei **read-only** — der Runner lernt Bot-Wall-Muster nie
selbst (False-Positive würden Jobs abbrechen). Bare Wörter wie „captcha“ gehören nicht in
`text:`-Pattern (Artikel über Captchas), in `url:`-Pattern dagegen schon (Frame mit
`/captcha/` im URL ist ein Widget).

**Profil-Wärmung** (Doku, manueller Schritt): headful Chromium unter Xvfb mit persistentem
Profil (`<profile_dir>/chromium`), gleiche Home-IP, menschenähnliches Timing — nie zwei
Browser auf einem Profil (Service stoppen für manuelles Vorbrowsen).

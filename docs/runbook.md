# Runbook — setup and verification on the Raspberry Pi

Target: Raspberry Pi 5 (8 GB), Raspberry Pi OS 64-bit, Python 3.12+.
Everything here is outbound-only: the runner opens no inbound ports.

## 1. Install

Proven on Raspberry Pi 5 (8 GB, headless) with Raspberry Pi OS Lite (Debian 13 "trixie",
native arm64 — no 32-bit/hybrid setup, that path is a dead end) and Python 3.13.5 (3.12+ ok):

```bash
sudo apt-get update
sudo apt-get install -y xvfb python3.13 python3.13-venv git
# Node.js 22 via NodeSource is required by Playwright (system node is too old):
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo bash -
sudo apt-get install -y nodejs          # /usr/bin/node  (PLAYWRIGHT_NODEJS_PATH)

sudo useradd --system --home /var/lib/pagerunner --shell /usr/sbin/nologin pagerunner
sudo mkdir -p /opt/pagerunner /etc/pagerunner /var/lib/pagerunner /opt/pagerunner-browsers
sudo git clone <deploy-key-clone-url> /opt/pagerunner   # HTTPS fails for a private repo -> deploy key
cd /opt/pagerunner
sudo python3.13 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo .venv/bin/pip install -e .
# shared, world-readable browser path for all users (PLAYWRIGHT_BROWSERS_PATH):
sudo PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers .venv/bin/python -m playwright install --with-deps chromium
```

## 2. Configure secrets (never in git)

```bash
sudo cp examples/env.example /etc/pagerunner/env
sudoedit /etc/pagerunner/env            # fill PAGE_RUNNER_* values
sudo chown root:pagerunner /etc/pagerunner/env
sudo chmod 600 /etc/pagerunner/env
```

Also set the proven Playwright variables (replace existing lines in the env file — never
append duplicates, systemd `EnvironmentFile` lets the *last* line win):

```
PLAYWRIGHT_NODEJS_PATH=/usr/bin/node
PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers
```

## 3. Profile store (personal data, local only)

```bash
sudo mkdir -p /var/lib/pagerunner/profile
sudo cp examples/profile_store.example.json /var/lib/pagerunner/profile/values.json
# replace the synthetic values with the real ones on the host only
sudo chown -R pagerunner:pagerunner /var/lib/pagerunner
sudo chmod 700 /var/lib/pagerunner/profile
sudo chmod 600 /var/lib/pagerunner/profile/values.json
```

Comfortable alternative (interactive, no echo, value never printed/logged — same pattern as
`credentials set`). The env file `/etc/pagerunner/env` is root-only (`0600`), so the CLI as
`pagerunner` cannot read it — pass the directories inline via `env` instead (this is the
designed fallback, see §5):

```bash
PR="sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile /opt/pagerunner/.venv/bin/python -m pagerunner"
$PR profile set name
$PR profile set phone
$PR profile list      # names only, never values
$PR profile delete phone
```

**Host-Scoping (B-46, Key-Vault-ähnlich):** Jeder Vault-Eintrag kann auf bestimmte Hosts
beschränkt werden — `profile set email_work --allow-host mail.work.example --allow-host '*.corp.local'`
bzw. `credentials set router --allow-host 192.168.0.1`. Ohne Angabe gilt `*` (alle Hosts,
abwärtskompatibel). Ein Job, dessen Host (oder ein `goto`-Step) nicht in der Liste des
referenzierten Refs steht, wird mit Taxonomie `ref_host_not_allowed` abgelehnt, **bevor** ein
Browser startet. Anzeige: `profile hosts` / `credentials hosts` (nur Namen, nie Werte).

**Live View (B-50):** L1 — Job-Feld `"record_video": true` zeichnet das ganze Job-Video als `artifacts/<job_id>.webm` (`0600`) auf; Pfad steht im Result (`video`, bei Fehler in `error.details.video`). Video-Content wird NICHT in die Cloud gepostet. L3 (manuell-interaktiv): Service stoppen, dann Xvfb-Display per wayvnc (loopback) + ssh-Tunnel (`ssh -L 5900:127.0.0.1:5900`) mit VNC-Client — nie zwei Browser auf einem Profil.

**Credential-Auto-Resolution nach Host (B-49):** Statt `auth.credential_ref` im Job kann eine
Mappingdatei `site_credentials.json` (liegt im Profile-Dir neben `values.json`/`site_profiles.json`: `<profile_dir>/site_credentials.json`, `0600`) pro Host den Ref vorgeben — der Runner löst bei
fehlendem `credential_ref` über längsten Host-Suffix auf (dann `default`), expliziter Ref gewinnt.
B-46-Host-Scope greift auf den aufgelösten Ref. CLI: `$PR sitecredential set 192.168.0.17 switch_17`
bzw. `sitecredential set default <ref>`, `sitecredential list`, `sitecredential delete <host>`
(Datei `0600`, nur Namen). Hinweis: Bei iframe-/frameset-basierten UIs (z. B. DrayTek/SmartLite) liegt `success_text` oft in einem Frame und ist im Hauptframe nicht sichtbar — dann `success_url_contains` oder Verifikation per `extract`-Step nach dem Login nutzen.

Jobs only ever carry the **ref name** (`"value_ref": "name"`) — values never leave the Pi
(not in chat, not in the job JSON, not in the cloud queue, not in git). If a `value_ref` is
missing, the job aborts with `profile_value_missing` and no value is leaked. To add a value
ad-hoc during a chat session: add it on the Pi with `profile set <ref>`, then re-run the job —
never type the value into the chat.

**Aliase/Alternativen (z. B. E-Mail-Alias statt Hauptadresse):** einfach mehrere benannte
Einträge pflegen und im Chat nur den Namen wählen — der Wert verlässt den Pi nie:

```bash
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile /opt/pagerunner/.venv/bin/python -m pagerunner profile set email        # Hauptadresse
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile /opt/pagerunner/.venv/bin/python -m pagerunner profile set email_alias  # Alias
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile /opt/pagerunner/.venv/bin/python -m pagerunner profile set phone_privat
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile /opt/pagerunner/.venv/bin/python -m pagerunner profile list
```

Chat: „nimm für E-Mail die Alias-Adresse“ → Job enthält `"value_ref": "email_alias"` — das
Modell sieht nur den Namen, nie den Wert. Gleiches Muster für `credential_ref` (Login).

**Standard-`value_ref`s (vorbelegt in `examples/profile_store.example.json`):** Für typische
Formularblöcke gibt es kanonische Namen — Jobs und Chat können diese direkt verwenden:

| Kanonischer Ref | Bedeutung | Aliase (lösen automatisch auf den kanonischen Key auf) |
| --- | --- | --- |
| `salutation` | Anrede | `anrede` |
| `first_name` | Vorname | `vorname` |
| `last_name` | Nachname | `nachname` |
| `name` | voller Name | — |
| `street` | Straße + Hausnummer | `adresse`, `strasse`, `straße` |
| `zip` | Postleitzahl | `plz`, `postleitzahl` |
| `city` | Ort | `ort` |
| `country` | Land | `land` |
| `email` | E-Mail-Adresse | `mail`, `e-mail` |
| `phone` | Telefonnummer | `telefon`, `telefonnummer` |
| `message` | Freitext (Nachricht/Petitionstext) | — |

Aliase werden case-insensitiv aufgelöst, wenn der exakte Key fehlt (`value_ref: "vorname"`
→ `first_name`); ein exakt vorhandener Key gewinnt immer. Die Kanonischen Namen stehen als
`STANDARD_VALUE_REFS` in `src/pagerunner/session/profile.py`, die Alias-Tabelle als
`VALUE_REF_ALIASES`. Weitere eigene Werte (z. B. `email_alias`) legst du wie gehabt mit
`profile set <ref>` an. Werte verlassen den Pi nie.

**Site-Profile (B-30):** pro Webseite das passende Wertepaar, ohne kryptische Einzel-Refs.
Mapping-Datei `site_profiles.json` (gleiches Verzeichnis wie `values.json`, `0600`) —
hält nur **Namen** (Profil → Host/`default` → logischer Feldname → vault-ref):

```bash
sudo cp examples/site_profiles.example.json /var/lib/pagerunner/profile/site_profiles.json
sudo chown pagerunner:pagerunner /var/lib/pagerunner/profile/site_profiles.json
sudo chmod 600 /var/lib/pagerunner/profile/site_profiles.json
# oder per CLI (zeigt/schreibt nur Namen, nie Werte):
$PR siteprofile set arbeit default email email_work
$PR siteprofile set arbeit rp-online.de email email_alias
$PR siteprofile list

**One-Shot-Setup (B-61)** — ein Kommando statt vieler: fragt die Felder interaktiv ab
(no echo, leer = überspringen), legt die Vault-Refs automatisch mit Host-Scope an
(bestehende globale Refs bleiben `*`, bestehende gescopte Refs bekommen den Host ergänzt)
und schreibt das Mapping selbst. Profilname ist default das erste Host-Label:

```bash
$PR siteprofile init campact.de --fields first_name,last_name,email,zip   # optional: --login
$PR siteprofile list
```

Danach im Job nur noch `"profile": "campact"` + logische Feldnamen als `value_ref`.
$PR siteprofile delete arbeit rp-online.de email
```

Der Job trägt optional `"profile": "arbeit"`; die Felder bleiben logisch
(`"value_ref": "email"`). Auflösung auf dem Pi: Profil + Host der Job-URL (längster
Suffix-Match, sonst `default`) → vault-ref → Wert. Fehlt ein Mapping-Eintrag → direkter
Vault-Lookup (abwärtskompatibel); ohne `profile` verhält sich alles wie bisher.
Unbekanntes Profil → Job bricht mit `profile_value_missing` ab (kein Leak).
Konzept: [site-profiles.md](site-profiles.md).

## 3b. Credentials for login jobs (stage C2, opt-in)

```bash
# enable + (optionally) restrict login targets in /etc/pagerunner/env:
#   PAGE_RUNNER_ALLOW_LOGIN_JOBS=true
#   PAGE_RUNNER_ALLOWED_HOSTS=*            # or e.g. home.local,192.168.1.10
sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile PAGE_RUNNER_STATE_DIR=/var/lib/pagerunner/state /opt/pagerunner/.venv/bin/python -m pagerunner credentials set homeassistant
# -> prompts for username/password (no echo); stored encrypted in
#    /var/lib/pagerunner/state/credentials.enc (key: credentials.key, mode 0600)
sudo -u pagerunner env PAGE_RUNNER_STATE_DIR=/var/lib/pagerunner/state /opt/pagerunner/.venv/bin/python -m pagerunner credentials list
```

The cloud/orchestrator only ever sees the `credential_ref` name — plaintext credentials
never leave the Pi, are never logged, and password fields are masked in screenshots.

## 4. Start the service

```bash
sudo cp deploy/pagerunner.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pagerunner
sudo systemctl status pagerunner --no-pager
sudo journalctl -u pagerunner -f        # structured JSON logs, correlated via job_id
```

## 5. Verify (acceptance checks)

| Check | Command | Expected |
| --- | --- | --- |
| Service up | `systemctl is-active pagerunner` | `active` |
| Health (loopback only) | `curl -s http://127.0.0.1:8080/health` | JSON with `status: ok`, version, counters |
| **No inbound port** | `ss -tlnp \| grep pagerunner` | only `127.0.0.1:8080`; nothing on `0.0.0.0`/LAN |
| Mock job end-to-end | serve mocksite first (`python3 -m http.server 8765 --bind 127.0.0.1 --directory /opt/pagerunner/mocksite`), then as service user with inline env (the env file is root-only) and **xvfb** (headless Pi!): `sudo -u pagerunner env PAGE_RUNNER_PROFILE_DIR=/var/lib/pagerunner/profile PAGE_RUNNER_ARTIFACT_DIR=/var/lib/pagerunner/artifacts PLAYWRIGHT_NODEJS_PATH=/usr/bin/node PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers xvfb-run -a /opt/pagerunner/.venv/bin/python -m pagerunner --job-file /opt/pagerunner/examples/job_mock_success.json` | result JSON `"status": "success"` + screenshot in artifacts dir, owned by pagerunner |
| Broken selector | job pointing at `broken.html` | `selector_not_found` + screenshot, no crash |
| Unsolvable captcha | `examples/job_mock_captcha.json` against `captcha.html` | `stage_b_required` within timeout |
| Kill + restart | `sudo systemctl restart pagerunner` then `pgrep -af chromium` | no leftover chromium processes (`KillMode=mixed` + session cleanup) |

The mock-site checks 3–5 are also automated as integration tests in CI
(`tests/test_smoke_mocksite.py`), so they run on every push without a Pi.

## 6. Operate

- Logs: `journalctl -u pagerunner -f` (JSON lines; filter with `jq 'select(.job_id=="..."')`).
- Deploy: pull-based and a human decision — no auto-pull on the Pi. The update script is
  versioned in the repo and run as the operator user:
  `bash /opt/pagerunner/tools/update-pagerunner.sh [--dry-run] [--yes]`
  (`git fetch` → diff review → pip install on `requirements.txt` change, editable
  reinstall on `pyproject.toml` change, unit copy + `daemon-reload` on unit change,
  chromium re-download with `PLAYWRIGHT_BROWSERS_PATH` on playwright bump → restart →
  health check). Rollback: `sudo git -C /opt/pagerunner reset --hard <sha>` + restart
  (editable install makes rollback instant).
  **Betriebsbestätigt 2027-01-01:** playwright-Bump 1.65.3→1.66.1 löste automatisch
  `playwright install chromium` (v1260, arm64) in `/opt/pagerunner-browsers` aus + Health grün.
- **Evidence retention (B-44) + perms (B-66):** artifacts (screenshots/videos/extracts)
  live in `/var/lib/pagerunner/artifacts`, files `0600`, dir `0700`. The daily systemd
  timer `pagerunner-artifacts.timer` runs `pagerunner artifacts prune`, deleting artifacts
  older than `PAGE_RUNNER_ARTIFACT_RETENTION_DAYS` (default 90, `0` = off) from
  `/etc/pagerunner/env`. Manual: `sudo -u pagerunner /opt/pagerunner/.venv/bin/python -m pagerunner artifacts prune [--days N]`.
  Check: `systemctl list-timers pagerunner-artifacts.timer`. The update script installs
  changed `deploy/*.service|*.timer` units and enables timers automatically.
- **Profil-Backup (B-47):** das persistente Chromium-Profil (`<profile_dir>/chromium` —
  Consent/Logins, Bot-Detection-Reputation) wird wöchentlich verschlüsselt gesichert:
  Timer `pagerunner-profile-backup.timer` (weekly, persistent) → `profilebackup create` + `prune`.
  Backups: `<state_dir>/profile-backups/profile-<UTC>.tar.gz.enc` (Fernet, gleicher Vault-Key wie
  der Credential-Store `<credentials_store>.key`, Datei 0600, Dir 0700; alle Browser-Profil-Dirs `chromium*` (inkl. Worker-Profile
  `chromium-w<i>` bei B-22), nie `values.json`/Credentials). Anzahl: `PAGE_RUNNER_PROFILE_BACKUP_KEEP` (default 4, 0 = alle behalten),
  Dir-Override: `PAGE_RUNNER_PROFILE_BACKUP_DIR`. Manuell: `sudo -u pagerunner … -m pagerunner profilebackup create|list|prune [--keep N]`.
  **Restore** (z. B. nach SD-Karten-Tausch): `sudo systemctl stop pagerunner`, dann
  `sudo -u pagerunner … -m pagerunner profilebackup restore <file> [--force]`, dann `sudo systemctl start pagerunner`.
  Guard: Backup/Restore verweigern sich, solange ein Chromium-Prozess läuft (nie zwei Browser auf einem Profil).
- **Politeness (B-27):** mit `PAGE_RUNNER_MIN_JOB_DELAY_S` (globaler Mindestabstand zwischen
  Job-Starts) und `PAGE_RUNNER_PER_HOST_DELAY_S` (Mindestabstand pro Ziel-Host) in
  `/etc/pagerunner/env` (Sekunden, default `0` = aus). Erzwungen vor jedem Job-Start, auch bei
  mehreren Workern (B-22) — Zustand persistent in `<state_dir>/politeness.json` (0600, Dir
  0700), überlebt Restarts. Gewartete Zeit steht im Journal (`B-27 politeness: waited …`) und
  im Result als `details.politeness_waited_s`.
- systemd `ReadWritePaths` allows writes only under `/var/lib/pagerunner` and
  `/opt/pagerunner` — new features must not write elsewhere without extending the unit.
- Stop: `sudo systemctl stop pagerunner` (chromium children are killed via `KillMode=mixed`).
- Rotation/retention of screenshots under `/var/lib/pagerunner/artifacts` is an operator
  decision; delete manually or via cron.

### Overlay-/Cookie-Banner-Bibliothek (lernt selbstständig mit)

Cookie-Banner und Paywall-/Consent-Overlays („Akzeptieren und weiter“, „Weiter mit Werbung“ …)
werden automatisch weggeklickt. Die Selektor-Quellen sind, in Reihenfolge:

1. eingebaute Liste in `src/pagerunner/executor/overlays.py` (`BUILTIN_ACCEPT_ALL_SELECTORS`),
2. Bibliothek im Repo: `/opt/pagerunner/data/overlay_selectors.txt` (eine Zeile pro Selektor,
   `#`-Kommentare erlaubt; per `git pull` aktualisierbar; Override: `PAGE_RUNNER_OVERLAY_LIBRARY_FILE`),
3. gelernte Datei auf dem Pi: `/var/lib/pagerunner/state/learned_overlay_selectors.txt`
   (Override: `PAGE_RUNNER_LEARNED_SELECTORS_FILE`). Wird jedes Mal, wenn ein Overlay
   erfolgreich geklickt wurde, um den funktionierenden Selektor ergänzt — dauerhaft, auch
   über Neustarts hinweg. Anschauen/z. B. sortieren: `cat /var/lib/pagerunner/state/learned_overlay_selectors.txt`.

Per Job kann ein expliziter `cookie_banner_selector` gesetzt werden — der gewinnt immer und
wird nach erfolgreichem Click ebenfalls in die gelernte Datei übernommen.

Site-spezifische Promo-Overlays (z. B. das Black-Friday-Widget auf welt.de, B-43) gehören als
eine Zeile in `data/overlay_selectors.txt` (Abschnitt „Site-specific promo overlays“); allgemeine
Modal-/Newsletter-Close-Buttons (B-43) in den Abschnitt „Generic promo / newsletter / modal close
buttons“ — beides greift seitenübergreifend auf jedem Job. Nie gegen Bot-Walls/Captchas loopen:
die melden wir sauber als `stage_b_required` (B-36).

Web-Components (z. B. rp-online.de: `<custom-button id="consentAccept">` auf `/info/consent/`)
werden automatisch mit abgedeckt: Der Host ist oft 0 Pixel groß, der echte Button liegt im
Shadow Root. Deshalb wird jeder Selektor zusätzlich als Shadow-Piercing-Variante
(`<selektor> :is(button, a, [role='button'], [class*='button'], [class*='btn'])`) geprüft und
es wird der erste **sichtbare** Treffer geklickt (`filter(visible=True).first`). Gegen
rp-online.de live verifiziert: Klick setzt `OptanonAlertBoxClosed` und navigiert weiter.

## 7. Orchestrator anbinden (Mistral-Cloud)

The contract is fixed in [orchestrator-api.md](orchestrator-api.md); test against the
reference mock first, then wire the real cloud endpoints:

```bash
# 0) locally/on a test host: run the mock orchestrator (contract reference impl)
python tools/mock_orchestrator.py --port 9000 --api-key dev-key \
    --jobs-dir examples --received-dir /tmp/received

# 1) on the Pi, /etc/pagerunner/env:
PAGE_RUNNER_JOB_ENDPOINT=https://<orchestrator-host>/jobs/next
PAGE_RUNNER_RESULT_ENDPOINT=https://<orchestrator-host>/results
PAGE_RUNNER_API_KEY=<secret>

# 2) restart and verify
sudo systemctl restart pagerunner
curl -s http://127.0.0.1:8080/health | jq '{jobs_processed, outbox_pending, last_poll}'
sudo journalctl -u pagerunner -f
```

Jobs arrive outbound-only every `PAGE_RUNNER_POLL_INTERVAL_S` (default 5 s); results
(incl. screenshots) are POSTed to `/results` and retried from the outbox on failure.

### Production wiring (Mistral App `pagerunner-orchestrator`, deployed 2026-11-21)

- App (Studio): id `01a1fb6b-9a5d-7512-967e-30a2dcb4a048`, env `production`
- Live URL: `https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run`
- Stand: Commit `2ee1d132a402f509d544716660cf4f06d94f900e` (2026-11-24; Intake-Alias-Normalisierung
  `form` → `form_submit`) — die aktuell laufende Version siehst du im Studio unter
  App → Deploy-Runs bzw. deployt neu mit `mistral apps deploy` im Orchestrator-Repo
- **Studio checklist for module `api`** (verified 2026-11-21 — without these the app 401s
  every request, because `orch_api_key` is resolved from the workspace secret at boot):
  1. Workspace → Secrets Manager: secret `ORCH_API_KEY` must exist (holds the random Bearer
     value; verified present). This is the single source of truth for the contract key.
  2. App → module `api` → **Secrets tab**: set **only** `MISTRAL_API_KEY` = a workspace API
     key with secrets read access (gateway `X-Api-Key`). **Do not set `ORCH_API_KEY` here** —
     a plain value would override the workspace-secret resolution and break the Bearer auth.
  3. App → module `api` → **Secrets-Tab** (bzw. separater **„Environment“/„Env vars“-Tab** des
     Moduls, falls vorhanden): zusätzlich `MISTRAL_SECRETS_ENABLED` = `true` eintragen.
     **Achtung:** Capability-Defaults werden in production NICHT automatisch injiziert —
     verifiziert: `env_var_names` des Moduls enthielt vor dem Setzen nur
     `DB_TYPE, MISTRAL_API_KEY, POSTGRES_*`, also ohne `MISTRAL_SECRETS_ENABLED`.
  4. **Modul neu starten** nach Änderung von Secrets/Env (kein Auto-Restart) — im Console
     App-Seite → Modul `api` → „Restart“/„Redeploy“ (production), oder per MCP
     `redeploy_app_module`.

On the Pi, `/etc/pagerunner/env` — **replace the lines, never append duplicates**:

```bash
PAGE_RUNNER_JOB_ENDPOINT=https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run/api/jobs/next
PAGE_RUNNER_RESULT_ENDPOINT=https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run/api/results
PAGE_RUNNER_API_KEY=<ORCH_API_KEY>
PAGE_RUNNER_GATEWAY_API_KEY=<MISTRAL_API_KEY>
```

### One-shot switch on the Pi — ONE command, no key copy-paste (recommended)

`tools/pi-cloud-switch.sh` does everything: `git pull` → resolve both keys automatically
(`MISTRAL_API_KEY` from the env or the `mistral` CLI config under `~/.mistral`,
`ORCH_API_KEY` from the Mistral workspace Secrets Manager) → write the 4 `PAGE_RUNNER_*`
lines into `/etc/pagerunner/env` (atomic, mode 0600, replace not append) → run the
frozen-contract gate against the live app (`--expect-empty`; keys are passed via the
environment only, never as argv, never printed) → **only on `CONTRACT CHECK PASSED`**:
`systemctl restart pagerunner` + health + socket check. Safe to re-run (idempotent).

```bash
# als root auf dem Pi — das ist alles:
sudo bash /opt/pagerunner/tools/pi-cloud-switch.sh

# Vorschau ohne jegliche Änderung (auch ohne root möglich):
bash /opt/pagerunner/tools/pi-cloud-switch.sh --dry-run
```

Prerequisites (once, as your normal user on the Pi):

```bash
# mistral CLI install -> binary lands in ~/.mistral/bin/mistral (Linux arm64 supported).
# If it is already installed but "command not found": that dir is just missing from PATH
# in this shell — new terminals get it via the profile the installer edits:
curl -fsSL https://mistral.ai/cli/install.sh | bash
export PATH="$HOME/.mistral/bin:$PATH"      # only needed in the current shell
mistral --version

# store the workspace API key ONCE. On a headless Pi there is no OS keychain, so
# --insecure-storage is required to persist the sign-in as a file. The key is piped
# via stdin (never as argv/history). If the SSH app does not send a newline after a
# paste, press Enter explicitly. Config dir: $MISTRAL_CONFIG_DIR or ~/.config/mistral —
# the switch script scans exactly these dirs for an api_key field in *.json:
printf 'API-Key: '
read -rs MISTRAL_KEY
printf '\n'
printf '%s\n' "$MISTRAL_KEY" | mistral login --api-key - --insecure-storage
unset MISTRAL_KEY
mistral whoami                              # sanity check

# fallback if the CLI login misbehaves: write the config file directly — the switch
# script only needs an api_key field in a *.json under ~/.config/mistral:
#   install -d -m700 ~/.config/mistral
#   printf 'API-Key: '; read -rs MISTRAL_KEY; printf '\n'
#   printf '{"api_key":"%s"}\n' "$MISTRAL_KEY" > ~/.config/mistral/config.json
#   chmod 600 ~/.config/mistral/config.json; unset MISTRAL_KEY
```

And set the app secrets (`MISTRAL_API_KEY`, `ORCH_API_KEY`) in Studio → app → Secrets.
The script then fetches `ORCH_API_KEY` from the workspace Secrets Manager itself.
Alternatives if the CLI is not wanted: export `MISTRAL_API_KEY` / `ORCH_API_KEY` in the
environment when calling the script, or drop a file like
`~/.config/mistral/config.json` containing `{"api_key": "mstrl_..."}` (mode 0600).
Never paste a key as a command argument — it lands in shell history; rotate any key
that was pasted in plain text (Studio → API keys → revoke).

Smoke job after the switch — one command, keys read from `/etc/pagerunner/env` by the
tool itself (never typed, never echoed, never in history). It sends the contract key as
`Authorization: Bearer` **and** `X-PageRunner-Key` (the Apps gateway strips Authorization)
plus `X-Api-Key` for the gateway:

```bash
# mocksite on the Pi so the job's loopback URL resolves (only needed for the mock job):
nohup python3 -m http.server 8765 --bind 127.0.0.1 --directory /opt/pagerunner/mocksite >/tmp/mocksite.log 2>&1 &

sudo /opt/pagerunner/.venv/bin/python /opt/pagerunner/tools/enqueue_job.py --job /opt/pagerunner/examples/job_mock_success.json
# -> POST .../api/jobs  job_id=mock-success-0001  ->  201

sleep 10
sudo journalctl -u pagerunner -n 30 --no-pager   # job consumed, result POSTed
curl -s http://127.0.0.1:8080/health | jq '{jobs_processed, outbox_pending, last_poll}'
```

### Manual switch (fallback, only if the script cannot run)

Set the 4 lines in `/etc/pagerunner/env` yourself (**replace, never append** — with systemd
the last duplicate line wins), then gate, then restart:

```bash
# 1) env setzen (4 Zeilen ersetzen), speichern mit Ctrl+O/Enter, Ctrl+X:
sudoedit /etc/pagerunner/env
#    PAGE_RUNNER_JOB_ENDPOINT=https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run/api/jobs/next
#    PAGE_RUNNER_RESULT_ENDPOINT=https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run/api/results
#    PAGE_RUNNER_API_KEY=<ORCH_API_KEY>
#    PAGE_RUNNER_GATEWAY_API_KEY=<MISTRAL_API_KEY>

# 2) repo aktualisieren + Gate gegen die Live-URL (muss CONTRACT CHECK PASSED liefern;
#    Keys kommen aus dem Env-File, nicht aus der Kommandozeile):
cd /opt/pagerunner && git pull
sudo sh -c 'set -a; . /etc/pagerunner/env; set +a; cd /opt/pagerunner && .venv/bin/python tools/contract_check.py --base-url https://c4ee6b0e-pagerunner-orchestrator-71244f8a-710a-483f-9e-3ab6b148.apps.mistral.run/api --expect-empty'

# 3) nur bei PASSED: Dienst neu starten + Health:
sudo systemctl restart pagerunner
curl -s http://127.0.0.1:8080/health | jq '{jobs_processed, outbox_pending, last_poll}'
sudo journalctl -u pagerunner -n 20 --no-pager
```

## 8. Local orchestrator (bridge until the cloud queue exists)

`tools/local_orchestrator.py` implements the same frozen contract locally, loopback-only
(`127.0.0.1:8090`), with folder semantics: drop `job_*.json` into
`/var/lib/local-orchestrator/incoming/` at any time (hot drop, FIFO by mtime); the claim
atomically moves the file to `active/` (visible in-progress job); results land in
`results/<timestamp>_<job_id>.json` (+ `.png` screenshot) and the claim is cleared.
The token comes from a `0600` root env file and is compared constant-time.

```bash
sudo mkdir -p /etc/local-orchestrator /var/lib/local-orchestrator
sudo cp deploy/local-orchestrator.service /etc/systemd/system/
printf 'LOCAL_ORCH_TOKEN=<secret>\n' | sudo tee /etc/local-orchestrator/env
sudo chown root:pagerunner /etc/local-orchestrator/env
sudo chmod 600 /etc/local-orchestrator/env
sudo systemctl daemon-reload && sudo systemctl enable --now local-orchestrator
# wire the runner to the bridge in /etc/pagerunner/env (replace lines, see §2):
#   PAGE_RUNNER_JOB_ENDPOINT=http://127.0.0.1:8090/jobs/next
#   PAGE_RUNNER_RESULT_ENDPOINT=http://127.0.0.1:8090/results
#   PAGE_RUNNER_API_KEY=<same secret>
sudo systemctl restart pagerunner
sudo ss -tlnp | grep -E '8080|8090'   # must show only 127.0.0.1:8080 and 127.0.0.1:8090
# smoke: sudo cp /opt/pagerunner/examples/job_mock_success.json /var/lib/local-orchestrator/incoming/
#        -> job appears in active/, result + screenshot in results/, health counts up
```

Switch to the cloud queue later by changing only the three env vars (see §7); then disable
the bridge: `sudo systemctl disable --now local-orchestrator`.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `playwright` browser missing | `playwright install` not run as the service user path | rerun `python -m playwright install --with-deps chromium` in the venv |
| Headful fails without X („Missing X server") | manual `--job-file` run on the headless Pi without a display | wrap manual runs: `xvfb-run -a ... -m pagerunner --job-file ...` (see §5); the systemd unit already wraps with `xvfb-run -a`, or set `PAGE_RUNNER_HEADLESS=true` |
| `job_rejected` for a job | stage C guard or schema | check `error.details` in the result JSON; never add credentials to jobs |
| Health port already in use | another process on 8080 | set `PAGE_RUNNER_HEALTH_PORT` in `/etc/pagerunner/env` |
| Result report fails | orchestrator endpoint down | check `network_error` in logs; the result is spooled in `/var/lib/pagerunner/outbox` and re-sent automatically (`ls` the dir, health shows `outbox_pending`) |
| Jobs report taxonomy `bot_detection` or `captcha_unsolvable` (with `details.bot_wall` = which pattern matched where) | site runs a bot wall / captcha challenge (Cloudflare, reCAPTCHA, hCaptcha, Friendly Captcha frcapi, DataDome, …) — the runner detects it after navigation/login/cookie banner and after every browse step (B-36), instead of failing with a misleading `selector_not_found` on the challenge page | **never retry the same job** — stop and report to the human (stage B). Options: wait and retry later with a warmed profile, or do the step manually. Extend `data/bot_wall_patterns.txt` (`url:`/`text:` patterns) if a specific site needs it; override file via `PAGE_RUNNER_BOT_WALL_PATTERNS_FILE`. Evidence screenshot is attached to the failed result |
| Single-user lockout on a LAN device: message page „If a user is logged in already, …“ (even `/logoff.htm` unreachable), jobs report taxonomy `session_blocked` | device allows only one active web session (e.g. DrayTek SmartLite); the session lives server-side until the device's own idle timeout (`web_timeout.js`, ~180 s) — a client-side logout/cookie drop cannot force it off | wait for the device timeout, or reboot the device if urgent; never retry against the lockout. Runner-side: B-51 releases the session after every auth job (`logout_url`/`logout_selector` + `isolate_session`, outcome `session_released`), B-56 reports `session_blocked` with the matched marker instead of a misleading `selector_not_found` |

## 10. Self-hosted CI-Runner auf dem Pi (B-64)

Der `integration`-Job des Workflows `ci` läuft auf einem **self-hosted Runner auf dem Pi**
(Label `pi`, Runner-Name `pi-runner`) — dort ist headful Chromium unter xvfb bewährt stabil
(der pagerunner-Service läuft genau so), im Gegensatz zu den flaky GH-hosted-Runnern (B-60).
Der Runner pollt **outbound** nach GitHub — passt zur Outbound-only-Architektur. Self-hosted
ist sicher, weil der Job nur auf `push` nach `main` feuert, nie auf Fork-PRs.

**Einmalig einrichten** (Token aus GitHub UI: Repo → Settings → Actions → Runners → „New runner“ → Linux/ARM64 kopieren — Token wird nie geloggt oder committet):

```bash
cd /opt/pagerunner
sudo bash tools/install-actions-runner.sh
# fragt interaktiv nach dem Token (read -s: kein Echo, landet nicht in der history)
# Alternativen: sudo -E env ACTIONS_RUNNER_TOKEN=<token> bash tools/install-actions-runner.sh
#               bash tools/install-actions-runner.sh --token <token>
# dry-run ohne Token/Netz: bash tools/install-actions-runner.sh --dry-run
```

Das Skript lädt `actions-runner-linux-arm64` (gepinnt, default `PI_RUNNER_VERSION=2.338.2`) nach
`/opt/actions-runner`, erstellt das CI-Venv `/opt/pagerunner-ci-venv` (aus `requirements-dev.txt` —
das Service-Venv `/opt/pagerunner/.venv` hat nur Runtime-Deps, **kein pytest**), registriert den
Runner (`config.sh --unattended`, Name `pi-runner`, Label `pi`) und installiert+startet
`deploy/actions-runner.service` (läuft als `pagerunner`, Env: `PLAYWRIGHT_BROWSERS_PATH=/opt/pagerunner-browsers`,
`PLAYWRIGHT_NODEJS_PATH=/usr/bin/node`, `PAGERUNNER_CHROMIUM_NO_SANDBOX=1`).
Achte auf die systemd-Härtung der Unit: `ReadWritePaths` darf nur Pfade enthalten, die es auch
gibt — sonst schlägt das Mount-Namespacing mit `226/NAMESPACE` fehl und der Service crash-loopt.

**Verifizieren:** `systemctl is-active actions-runner.service`; GitHub UI → Settings → Actions →
Runners zeigt `pi-runner` als „Idle"; nach dem nächsten Push auf `main` läuft der Job
`integration` im Workflow `ci` auf dem Pi (Actions-Tab → Run → Job „integration“ → „Running on
pi-runner“). Der Job testet den gepushten Commit: `PYTHONPATH=$GITHUB_WORKSPACE/src` mit dem
CI-Venv `/opt/pagerunner-ci-venv` (nicht das editable /opt/pagerunner), headful via `xvfb-run`.

**Deinstallieren:** GitHub UI → Runners → Runner entfernen, dann
`sudo systemctl disable --now actions-runner.service && sudo rm -rf /opt/actions-runner`.

Hinweis: ist der Pi offline, bleibt der non-blocking `integration`-Job in der Queue hängen
(continue-on-error) und läuft beim nächsten Push — merges blockiert das nie (`unit` ist der
gate, auf GH-hosted).

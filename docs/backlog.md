# Backlog (product-owner view)

Prioritized discussion basis. Status values: `done`, `next`, `planned`, `parked`.
Priorities: P0 = needed for the current milestone to be trustworthy, P1 = next
milestone, P2 = later, P3 = idea/parked.

## Done

| ID | Priority | Item | Status |
| --- | --- | --- | --- |
| B-01 | P0 | MVP-1: runner core on `main` — contracts, validator, executor, reporter, health, tests, CI green | done |
| B-02 | P0 | Repo hardening for external review: LICENSE, SECURITY.md, CONTRIBUTING.md, templates, runbook, gitleaks + coverage in CI | done |
| B-03 | P0 | Result outbox (no result lost on network failure) + job idempotency (`processed.json`) | done |
| B-10 | P0 | Login feature (stage C2): encrypted local credential store (Fernet/AES-GCM, key `0600`), `auth` block in job schema, login step, screenshot masking of password fields, policy flags `PAGE_RUNNER_ALLOW_LOGIN_JOBS` (default false) + `PAGE_RUNNER_ALLOWED_HOSTS` (default `["*"]`); C1 banking/payment always blocked; mock login page + tests | done |
| B-13 | P1 | Credential-usage audit log: `credential_ref` + timestamp only, never values (shipped with B-10) | done |
| B-11 | P0 | Pi in Betrieb: PageRunner installiert und lauffähig (PO confirmation); acceptance checks per runbook still to be reported back | done |
| B-29 | P0 | Local orchestrator into the repo (bridge): `tools/local_orchestrator.py` (contract paths `/jobs/next` + `/results`, hot-drop `incoming/`, visible claim in `active/`, timestamped collision-free `results/`, contract-schema validation, constant-time token from `0600` env file, loopback-only) + `deploy/local-orchestrator.service` + contract tests; fixes from briefing v2: `.coverage` untracked + gitignore, runbook xvfb/env-duplicate/Pi-facts, mock screenshot naming | done |
| B-31 | P0 | **Chat-Intake live**: Studio HTTP connector `PiPageRunner` → `POST /api/intake/jobs` + `GET /api/intake/results/{job_id}` (chunked `screenshot/part/part_size`); spec fixes (server URL = app root, natural-language tool descriptions); gateway dual-header auth (`X-PageRunner-Key`) | done | verified live 2026-11-23: enqueue 201 → Pi claim → readback; rp-online.de demo `final_url=https://rp-online.de/` |
| B-32 | P1 | **Overlay/Cookie/Paywall auto-accept**: selector library (`data/overlay_selectors.txt` + self-learning file on the Pi), iframe search, shadow-DOM piercing (`filter(visible=True).first`), per-job viewport/full_page/image options, outcome fields in journal log | done | verified live vs rp-online.de consent (`OptanonAlertBoxClosed` set, navigates away from `/info/consent/`) |
| B-33 | P1 | **Phase-3 webhook intake docs**: Slack/E-Mail → Studio trigger → agent/workflow with PiPageRunner connector → `/api/intake/jobs` (`docs/webhook-intake.md` + agent prompt template + guard tests) | done (docs) | Umsetzung **depriorisiert** (PO 2026-11-26), technisch aber möglich: raw API `GET /v1/webhooks` + `GET /v1/triggers` = **200** (MCP `list_webhooks`/`list_triggers` 403 ist Tier-Lookup-Artefakt, kein Plan-Gate); Slack-Webhook vorhanden + Trigger-Muster bewiesen (`sol-trigger-slack-v2` → workflow `wake`, Filter auf `message_posted`); Managed Deployments laufen (`sol-wake-live`). Nächster Schritt bei Umsetzung: Intake-Workflow in `pagerunner-orchestrator` + Managed Deployment + `POST /v1/triggers` — bis dahin Chat-Intake (B-31) |
| B-34 | P1 | Local value management & ops: `pagerunner profile set/list/delete` (no echo, `0600`), clean error for unreadable `--env-file` (inline-env hint), alias pattern via multiple refs | done | see runbook §3; site-profile mapping = B-30 |

## MVP-2 (current milestone)

| ID | Priority | Item | Status | Notes |
| --- | --- | --- | --- | --- |
| B-28 | P0 | **Orchestrator-Queue (Mistral-Cloud)**: app `pagerunner-orchestrator` deployed 2026-11-21; Pi switched via `tools/pi-cloud-switch.sh`, contract check PASSED, polls live (204); intake+readback via connector (B-31); app-level `ORCH_API_KEY` removed again (workspace secret only) + module redeployed and verified (no 401, enqueue 201) | done | full notes in `docs/cloud-orchestrator.md` / runbook §7 |
| B-12 | P1 | Hard per-job watchdog timeout (process-level kill of a hanging browser, beyond Playwright timeouts) | done | umgesetzt: `_Watchdog` in `runner.py` (Deadline = `timeout_s` + 30 s Grace; SIGKILL der Browser-Child-Prozesse via procfs, kein psutil nötig), Fehler wird auf Taxonomie `timeout` gemappt; `BrowserSession.kill()` in `executor/browser.py`; Unit-Tests (procfs-Filter, Watchdog fire/cancel, Runner-Mapping inkl. Retry) — schützt vor hängenden Seiten |
| B-37 | P1 | **Job-Typ `browse` (Alias `navigate`) — „komplexere Navigation"**: Schrittliste (`goto`/`click`/`fill`/`wait_for_*`/`scroll`/`screenshot`) mit Verifikation je Schritt, Ergebnis = Result + Screenshot; Orchestrator steuert die Navigation iterativ über die Screenshots (kein LLM im Runner). Inkl. optionalem `auth`-Block für LAN-Geräte wie den Router (`credential_ref` + Host in `PAGE_RUNNER_ALLOWED_HOSTS`, C2-Opt-in; C1 bleibt in jedem Job-Typ hart geblockt). Use-Cases: rp-online.de Rubrik/Ortsteil → Artikel öffnen → Screenshot; Router-Login + Konfiguration speichern. Vollständige Anforderung: [browse-jobs.md](browse-jobs.md) | done | Runner PR #56 (`47bf2cb`) + Orchestrator PR #1 (`aa226f1`, Aliase `navigate`/`navigation`/`navigieren`/`browsen` → `browse`); **live verifiziert 2026-11-26**: Job `browse-e2e-0001` via Connector als `type: "navigate"` enqueued → Pi `success`, `final_url=…/article.html` + Screenshot. Deckt B-21 teilweise ab |

## Later milestones

| ID | Priority | Item | Status | Notes |
| --- | --- | --- | --- | --- |
| B-20 | P1 | More field actions: select dropdown, radio, date picker | done | umgesetzt: `FormField.action` = fill/check/select/date/radio; select matcht value dann label, radio braucht kein `value_ref`, alle Aktionen verifiziert (input_value/selectedOption/is_checked); Contract regeneriert; Unit-Tests (Fake-Locator) + Integration gegen mocksite (select/radio/date im Formular) |
| B-21 | P2 | New job types: `monitor` (page check → diff/report), multi-step petition flow | planned | reuses executor steps |
| B-22 | P2 | Concurrency > 1 (`PAGE_RUNNER_MAX_CONCURRENCY`) with isolated browser contexts | planned | MVP runs 1 job at a time by design |
| B-23 | P2 | TPM2 sealing of the credential-store key (hardware-bound) | planned | after B-10; Pi needs a TPM HAT |
| B-24 | P2 | Go public: enable Secret Scanning/push protection (free for public), community health files, announcement | planned | repo is already public-ready (no personal data in history) |
| B-25 | P3 | Optional OS-keyring backend for the credential store (SecretService) when a desktop session exists | parked | headless Pi uses the encrypted-file backend |
| B-26 | P3 | Image-captcha solving attempt with strict limits; otherwise stage B | parked | never loop against bot detection |
| B-27 | P3 | Politeness config: minimum delay between jobs / per-host rate limits | parked | good-citizen behaviour |
| B-30 | P1 | **Site-Profile**: pro Webseite passendes Wertepaar wählen (Alias vs. Haupt-Mail, privat vs. Arbeit) — Mapping-Layer `site_profiles.json` + optionales Job-Feld `profile`; Werte bleiben im Pi-Vault, Jobs/Chat tragen nur Namen (`value_ref` logisch, Auflösung auf dem Pi). Konzept: [site-profiles.md](site-profiles.md) | done | PR #58 (`0cc45c0`): `session/site_profiles.py`, Job-Feld `profile` (Contract), CLI `siteprofile list/set/delete`, Auflösung in `form_submit`/`browse`. **Live verifiziert 2026-11-26**: `prof-e2e-a2` (localhost + profile arbeit) success mit gemapptem Probe-Wert; `prof-e2e-c2` (127.0.0.1 + profile) failed/timeout am default-Mapping; ohne profile success (abwärtskompatibel); fehlender gemappter Ref → `profile_value_missing` ohne Leak. Rohwert-Override im Job bleibt verboten |
| B-35 | P2 | Element-Screenshot als Job-Option `screenshot_selector` (Clip um Selektor, z. B. nur Bestätigungsbereich statt full page/viewport) | planned | angeboten; Pi-Entscheidung offen |
| B-36 | P2 | **Bot-Detection-Resilienz mit echten Referenzfällen (z. B. zeit.de)**: Bot-Walls früh erkennen (Textmuster), sauber mit `bot_detection`/`stage_b_required` + Screenshot abbrechen, nie endlos retryen; Profil-Wärmung dokumentieren (headful Chromium unter Xvfb, persistentes Profil `<profile_dir>/chromium`, gleiche Home-IP, menschenähnliches Timing) und optional manuelles Vorbrowsen mit demselben Profil (Service stoppen, nie zwei Browser auf einem Profil) | planned | Referenzfall: zeit.de erkennt die Automatisierung; PoW-/Bild-Captcha-Lösung bleibt unter B-26 geparkt — nie gegen Bot-Erkennung loopen |
| B-38 | P2 | **Delta-/Gap-Analyse: Azure Playwright Browser vs. PageRunner (Pi + MCP-Connector)** — Gegenüberstellung, was in Azure aufgebaut ist (Cloud-Browser-Service) vs. was hier läuft (lokaler Runner auf dem Pi, angebunden über Mistral-Studio-HTTP-Connector `PiPageRunner` → Orchestrator-App → Queue → Pi). Zu klären: Latenz & Timeouts, Profil-Persistenz (Azure-Cloud-Profil vs. lokales persistentes Profil auf dem Pi), Egress-IP/Reputation (Azure vs. Home-IP), Secrets (Key Vault vs. lokaler Vault `0600`), Stage-C-Policy (wo wird C1/C2 entschieden), Inbound-Netz (Azure-Endpoint vs. outbound-only Pi), Betrieb/Kosten/Logs, Bot-Detection-Verhalten. Danach: konkrete Gap-Liste mit Aufwand, gezielt schließen | planned | Analyse zuerst (Vergleichsmatrix), dann Gap-Liste; keine Code-Änderung ohne PO-Entscheid |
| B-39 | P2 | **Connector-Rate-Limit beim Polling** (beobachtet 2026-11-27: Vibe-Connector-Gateway antwortet mit HTTP 429 „rate limit exceeded" auf `health`/`get_pagerunner_result` nach schnellen Polling-Schleifen — 10–120 Aufrufe pro Runde, weil es im Sandbox-Programm kein `sleep` gibt; Fenster 60 s, Reset 00:01:57 UTC; kein Job und keine Daten verloren, Retry-Callback wurde mit „Jetzt antworten" quittiert; Auslöser war Job `welt-reg-nl-0004`, dessen Browser 150 s an einem fehlenden Selektor hing, bis der Watchdog ihn killte). Optionen offen: (a) selbst gedrosseltes Polling (längere Intervalle, Backoff, max. Aufrufe/Minute), (b) queued/push-Design bzw. connector-seitig blockierendes Warten auf das Ergebnis, (c) serverseitiges Long-Poll am Intake-Readback | planned | technische Lösung wird noch diskutiert (PO); Polling skaliert schlecht bei Jobs mit langer Laufzeit (Watchdog bis 150 s) |

## Dependency policy (PO decision 2026-11-17)

Always use current, maintained library versions (future-proof, robust, secure,
updatable). All dependencies are pinned to exact current versions in
`requirements.txt` / `requirements-dev.txt`; Dependabot proposes weekly updates
(including majors — each is validated by the full CI before merge). CI actions and
pre-commit hooks are pinned to current tags.

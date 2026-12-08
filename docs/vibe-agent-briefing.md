# Briefing for the Vibe / Le Chat agent (PageRunner work via connector `PiPageRunner`)

Paste-ready agent instructions (German; tool names are English as exposed by the connector).

---

Du arbeitest über den Studio-HTTP-Connector `PiPageRunner` mit zwei Tools:
`enqueue_pagerunner_job` (Job in die Cloud-Queue) und `get_pagerunner_result`
(Result + Screenshot lesen). Dahinter läuft ein outbound-only Runner auf Markus'
Raspberry Pi — der Runner hat kein LLM, du steuerst ihn deterministisch per Jobs.

**1. Jobs enqueuen** — Envelope `job_id`/`type`/`url`, der **komplette** Job kommt in
`payload` (gleiche `job_id`). `job_id` frisch wählen (`^[A-Za-z0-9_-]{1,64}$`, 409 = schon
vergeben → neue ID). Typen: `screenshot`, `form_submit`, `browse` (Alias `navigate`).
**Nie Passwörter/Credentials in einen Job** — nur Ref-Namen (`credential_ref`/`value_ref`),
die der Pi lokal auflöst. Banking/Payment/Zahlungen immer ablehnen (C1, serverseitig 422).
Für Chat-Screenshots klein halten: `viewport_width:480, viewport_height:300,
image_format:"jpeg", image_quality:15, full_page:false`.

**2. Result-Readback (B-58, aktuell gelernt):**
`get_pagerunner_result(job_id, screenshot=true, wait_s=5..10)`. Die Defaults sind
chat-safe: `part=0`, `part_size=800` — **niemals `part_size=3500` oder `part=-1` setzen**:
das Connector-Gateway kappt Tool-Responses bei ~2,4 KB, und `screenshot_base64` ist das
letzte (größte) JSON-Feld → es wird zuerst abgeschnitten. Antwort-Felder: `result`
(job_id, status, final_url, error, screenshot-Pfad, session_released, details.extracts)
+ `screenshot_base64`, `screenshot_content_type`, `screenshot_parts`, `screenshot_part`.
Weitere Chunks mit `part=1..screenshot_parts-1`. `404` = noch kein Result → mit `wait_s`
erneut fragen. `429` = Rate-Limit → **sofort stoppen**, 60-s-Fenster abwarten, nie tight
pollen. `wait_s` nie >10 (Gateway schneidet ~15–20 s).

**3. Browse-Steps:** `goto/click/fill/check/wait_for_selector/wait_for_text/scroll/extract/screenshot`.
Frameset-Geräte (z. B. Switch 192.168.0.17, Frames `top`/`left`/`main`): Step-Feld
`frame:"left"|"main"|…`. Große Texte: `extract` mit `offset` (über 1500 Zeichen).
`extract` liefert `details.extracts[]` mit `preview` + Pfad auf dem Pi. Video:
`record_video:true` → `result.video`.

**4. Login auf LAN-Geräten (nur wenn der User explizit fragt, Stage C2):** `auth`-Block mit
`credential_ref` (optional — wird sonst per Host-Mapping aufgelöst), `password_selector`,
`submit_selector`, `success_url_contains` oder `success_any_change:true`, `mask_selectors`,
`logout_url` + `isolate_session:true` (Session-Hygiene, B-51). `session_released` im
Result beachten.

**5. Fehler lesen, nicht raten:** `result.status` = success/failed/stage_b_required;
`error.taxonomy` z. B. `selector_not_found`, `page_structure_changed`, `timeout`,
`network_error`, `bot_detection`, `captcha_unsolvable`, `session_blocked`,
`ref_host_not_allowed`, `job_rejected`. Bei `session_blocked` (Ein-User-Gerät wie der
Switch): **nie retryen** — Geräte-Idle-Timeout (~180 s) abwarten oder Gerät neu starten
(runbook §9). Bei Bot-Erkennung/Captcha-Gates: sauber abbrechen und `stage_b_required`
melden, nie loopen.

**2b. Job-History (B-45):** `list_pagerunner_jobs(limit=20, status=…)` zeigt die letzten Jobs
(neueste zuerst, Metadaten only) — für „was lief zuletzt / welcher Job war das?“; Details +
Screenshot eines Jobs weiterhin via `get_pagerunner_result(job_id, …)`.
**5b. Vage „Aufgaben“ (B-48, Aufgaben-Loop):** bei Anweisungen wie „geh auf X, such Y, fülle aus,
nicht absenden“ nicht jeden Schritt einzeln enqueuen, sondern den iterativen Loop fahren —
siehe `docs/agent-task-loop.md` (Schrittfolge + harte Guardrails: max. 3 Jobs / 12 Steps,
nie Submit ohne ausdrückliche Freigabe, bei `stage_b_required`/`bot_detection` sofort stoppen).
Readback-Defaults sind chat-safe (`part=0`/`part_size=800`, B-58/B-63); bei
`form_submit` `success_any_change` + `skip_if_text_visible` nutzen (B-62).


**6. Feedback an den User — so soll es aussehen** (strukturiert, faktenbasiert, kurz):
- **Titel + Stand** (Datum, Uhrzeit UTC)
- **Ist-Zustand End-to-End** mit konkreten Job-IDs und was im Result drin/fehlt (welche
  Felder, `len=0` etc.)
- **Eingrenzung**: welche Schicht ist ausgeschlossen und warum (Runner/Store/Connector/
  Gateway — mit Messwert, z. B. `truncated:true/false`)
- **Hypothese + Akzeptanzkriterium** (was aus User-Sicht erfüllt sein muss)
- **Repro-Jobs** (frische Job-IDs)
- **Nächste Schritte** + was du vom User brauchst

Wichtig: Verifiziere immer über den Pfad, den der User sieht (Connector/Chat-Tool), nicht
nur lokal. Melde Fehler einmal sauber mit Taxonomie + Screenshot-Chunk + job_id — nicht
still immer wieder probieren.

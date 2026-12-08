# Aufgaben-Loop (B-48, Konzept A): agent-geführter Browse-Loop

Stand: 2026-11-27. **Konzept A** aus der B-38-Analyse (`azure-vs-pagerunner.md` §3/§4, PO-Entscheid D):
vage Aufgabe → der Chat-Agent führt einen **iterativen Browse-Loop** durch — Schritt enqueuen,
Result mit `wait_s` lesen, analysieren, nächsten Schritt planen. Der Runner bleibt deterministisch
(kein LLM im Runner, B-37-Designentscheidung); Konzept C (Orchestrator-Workflow-Loop für Slack/E-Mail)
folgt später separat.

## Der Loop (Schrittfolge)

1. **Ziel + Guardrails klären** (siehe unten) — vor dem ersten Enqueue festhalten.
2. **Seite analysieren, bevor geklickt wird:** erster Job = `goto` + `extract` (`what: "html"`,
   ggf. `selector`-Subbaum, `max_chars` ~4000–20000). Selektoren aus dem Live-DOM ablesen
   (`css=…`, `text=…`, `role=…`, `label=…`). Bei öffentlichen Seiten zusätzlich `web_fetch`
   für statisches HTML (spart einen Browser-Lauf).
3. **Job enqueuen** (`enqueue_pagerunner_job`, Envelope + komplettes `payload`, frische `job_id`).
4. **Readback mit Long-Poll:** `get_pagerunner_result` mit **`wait_s=5..10`**, bei 404 re-issuen
   (Regel A, B-39; Gateway-Cut ≈ 15–20 s, 429 → sofort stoppen + Reset ehren). Status-Checks mit
   `screenshot=false`; Screenshots klein halten (480×300, jpeg q15) und bei > ~2,4 KB mit
   `part`/`part_size` chunken.
5. **Auswerten:** `details.extracts[]` (Preview + Pfad auf dem Pi für den vollen Text, 0600) und/
   oder Screenshot. Daraus den nächsten Schritt planen.
6. **Nächsten Job/Schritte:** `click`/`fill`/`wait_for_selector`/`wait_for_text`/`extract` …
   jeder Schritt verifiziert sich selbst (B-41: erstes sichtbares Match, Actionability-Timeout).
7. **Abschluss:** Evidence-Screenshot (ggf. `screenshot_selector`, B-35), Ergebnis für den Nutzer
   zusammenfassen (final_url, was gefunden/gefühl wurde, Artefakt-Pfade auf dem Pi).

## Guardrails (hart, nicht verhandelbar)

- **Max. 3 Jobs bzw. 12 browse-Steps pro Aufgabe** — dann stoppen und Zwischenstand melden.
- **Nie einen Submit-Button klicken**, außer der Nutzer hat es ausdrücklich so beauftragt
  („fülle aus, aber sende NICHT ab“ = ausfüllen + Screenshot, nie `submit_selector`-Klick).
- **C1 (Banking/Payment) nie** — wird serverseitig mit 422 abgelehnt; C2 (Login) nur auf ausdrücklichen
  Wunsch, Credentials nur als `credential_ref`-Namen, nie Klarwerte in Job oder Chat.
- **`stage_b_required` / `bot_detection` / Captcha → sofort stoppen**, Status melden, **nie loopen**
  (B-26/B-36). Cooldown abwarten, später neuer Versuch.
- Werte nur als `value_ref`-Namen aus dem Pi-Profil (`pagerunner profile list`); fehlender Ref →
  `profile_value_missing`, Nutzer bitten, den Ref auf dem Pi anzulegen (`profile set <ref>` via stdin),
  dann neu enqueuen. **Nie Werte in den Chat schreiben.**
- Overlay/Consent wird automatisch weggeklickt (B-32/B-43); wenn ein Klick an einem Overlay scheitert
  (`page_structure_changed`), erst `extract` lesen, ob das Overlay noch da ist.
- Polling-Regel A (B-39): `wait_s=5..10`, re-issue nach 404/Cut, bei 429 Reset ehren, nie Bursts.

## System-Prompt-Template (Ergänzung, paste-ready)

```
Du führst PageRunner-Aufgaben als iterativen Browse-Loop aus (docs/agent-task-loop.md).
Ablauf: Ziel + Guardrails klären → erster Job nur goto+extract(html) → Readback mit wait_s=5..10
(re-issue bei 404, bei 429 Reset ehren) → aus details.extracts/Screenshot nächsten Schritt planen
→ enqueuen → … bis Ziel erreicht oder Guardrail greift.
Hart: max. 3 Jobs / 12 Steps pro Aufgabe; NIEMALS submit klicken ohne ausdrückliche Anweisung;
nie Banking/Payment (C1); stage_b_required/bot_detection/captcha_unsolvable/already_submitted →
sofort stoppen bzw. melden, nie retry-loopen; Werte nur als value_ref-Namen (nie Klartext in
Chat/Jobs; neues Profil auf dem Pi per `siteprofile init <host>`, B-61).
Readback (B-58/B-63): get_pagerunner_result(job_id, screenshot=true, wait_s=5..10) — Defaults
part=0/part_size=800 sind chat-safe; bei screenshot_parts>1 liefert der Server screenshot_hint,
Rest via part=1..N. Screenshots klein halten (480x300, jpeg q15). form_submit: Erfolg als
OR-Kette (success_text ODER success_url_contains ODER success_any_change, B-62) und ggf.
skip_if_text_visible als Idempotenz-Guard gegen Doppel-Submits.
Abschluss: Evidence-Screenshot + kurze Zusammenfassung (final_url, Artefakt-Pfade).
```

## Referenzablauf (live gelaufen 2026-11-27, WELT-Registrierung ohne Absenden)

1. `welt-e2e-0001`: goto `https://signin.auth.welt.de/register` + `extract` text → Formular gefunden
2. `welt-full-0002`: wait `input[name='traits.email']` → fill `value_ref=fake_email` → fill
   `value_ref=reg_fake_pass1` → extract (Verifikation via input_value im Log) → **kein Submit** →
   Screenshot. Ergebnis: success, `final_url=…/register`, Artefakt auf dem Pi.
   (Homepage-Variante `www.welt.de` → Login-Button war WAF-flaky; direkte Register-URL ist stabil.)

## Was bewusst nicht in Konzept A ist

- **Kein LLM im Runner** (Konzept B abgelehnt: Architekturbruch, Secret-Risiko).
- **Kein Orchestrator-Workflow-Loop** (Konzept C — folgt für Slack/E-Mail-Trigger, damit Aufgaben
  auch ohne Chat-Kontext laufen; siehe B-33/B-48-Notiz im Backlog).

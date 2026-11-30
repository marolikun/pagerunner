# Site-Profile: passende Werte pro Webseite (Alias vs. Haupt-Mail, privat vs. Arbeit …)

> **Status:** implementiert (B-30) — `session/site_profiles.py` (`site_profiles.json`,
> `0600`, längster Suffix-Match + `default`-Fallback), optionales Job-Feld `profile`
> (Contract `job.schema.json`), CLI `pagerunner siteprofile list/set/delete`,
> Auflösung in `ProfileStore.get_resolved` (Executor `form_submit` + `browse`).
> Backwards kompatibel: ohne `profile` / ohne Mapping-Eintrag direkter Vault-Lookup;
> unbekanntes Profil → `profile_value_missing`.

## Problem heute
Der Vault ist flach (`values.json`: name → wert) und der Job trägt `value_ref`. derselbe
logische Feldname (z. B. `email`) braucht aber pro Seite unterschiedliche Werte — das wird
mit kryptischen Einzel-Refs (`email_alias2`, `email_firma`) unübersichtlich, und „regelmäßig
verändert“ ist umständlich.

## Konzept (Invarianten bleiben: Werte verlassen den Pi nie)

1. **Vault bleibt die einzige Wert-Ablage**: `values.json` (dir `0700`, file `0600`), alle
   echten Werte — ggf. mehrere pro Attribut: `email`, `email_alias`, `email_work`, …
   (`pagerunner profile set/list/delete`, siehe Runbook §3).
2. **Neu: Mapping-Layer `site_profiles.json`** (gleiches Verzeichnis, `0600`):
   Profilname → host (oder `"default"`) → logischer Feldname → vault-ref:

   ```json
   {
     "privat":     {"default": {"email": "email", "name": "name", "phone": "phone_privat"}},
     "arbeit":     {"default": {"email": "email_work", "name": "name_work"},
                    "firma.example": {"email": "email_firma"}},
     "newsletter": {"default": {"email": "email_alias"},
                    "rp-online.de": {"email": "email_alias"}}
   }
   ```

3. **Job bekommt ein optionales Feld `profile`** (Profilname, gleiches Pattern wie `job_id`).
   Die Formularfelder tragen weiterhin nur den **logischen Namen** (`"value_ref": "email"`).
   Erst der **Pi** löst auf: `profile` + URL-Host der Job-URL → vault-ref → Wert.
   Ohne `profile` verhält sich alles wie heute (direkter Vault-Lookup) — abwärtskompatibel.
4. **Chat/Cloud/Queue sehen nur Namen**: Profilname, logische Feldnamen, Host. Niemals Werte.
   Unbekanntes Profil/Feld → Job bricht ab mit `profile_value_missing` (kein Leak).
5. **CLI**: `pagerunner profile …` (Vault, existiert) + neu `pagerunner siteprofile list/set/delete`
   (Mapping, nur auf dem Pi; `list` zeigt nur Namen).
6. **Host-Matching**: längster Suffix-Match (`news.rp-online.de` → `rp-online.de`), sonst
   `default`; optional zusätzlich gegen `PAGE_RUNNER_ALLOWED_HOSTS` härten.
7. **Ändern/rotieren zentral**: Wert einmal im Vault ändern (`profile set email_work …`) →
   alle Sites mit diesem Ref sind sofort aktuell. Per-Site-Override = anderer Ref im Mapping.

## One-Shot-Setup (B-61)

Statt die Schritte einzeln auszuführen, genügt ein interaktives Kommando auf dem Pi:

```bash
pagerunner siteprofile init campact.de --fields first_name,last_name,email,zip   # optional: --login
```

Es fragt jedes Feld einmal ab (no echo, leer = überspringen), legt die Vault-Refs mit
`allowed_hosts=[campact.de]` an (bestehende globale Refs bleiben `*`, nie verengt) und
schreibt das Mapping `campact -> campact.de -> {first_name: first_name, …}` selbst.
`--login` legt zusätzlich Credential + `site_credentials.json`-Mapping an. Werte werden
nie gedruckt oder geloggt. Jobs danach: `"profile": "campact"` + logische Feldnamen.

## Alternativen (verworfen)
- Pro-Site-Dateien (`values@host.json`): mehr Dateien/Permissions, gleiche Sicherheit,
  schlechtere Übersicht — der Vault bleibt zentral, nur das Mapping kommt dazu.
- Rohwert-Override im Job: **bleibt verboten** — der Wert würde in Cloud-Queue und
  Chat-Historie landen. „Überschreiben“ geht immer über einen anderen **Ref-Namen**.

## Umsetzung (späterer PR, Reihenfolge)
1. Job-Schema: `profile: str | None = None` (Pattern `^[A-Za-z0-9_-]{1,64}$`) + Schema-Regen +
   Validator + Tests (`docs/contracts/job.schema.json`).
2. `SiteProfileStore` neben `session/profile.py` + CLI `pagerunner siteprofile …` + Tests.
3. Runner: `_fill_field` löst `value_ref` über Profil + Job-URL-Host auf; Fehler →
   `profile_value_missing` (bestehender Taxonomie-Pfad).
4. Spec/Doku: `profile` in der Tool-Beschreibung der Spec; Chat: „mit meinem Arbeits-Profil“
   → `"profile": "arbeit"`. Runbook §3, `webhook-intake.md`, `architecture.md` aktualisieren.
5. Guard-Tests: Backlog-Eintrag + Doku verlinkt; Schema enthält `profile`.

## Sicherheit
- Werte nur im Vault (`0600`); Mapping enthält nur Namen. Cloud/Chat/Queue tragen nie Werte.
- C1 (Banking/Payment) und C2 (Login, Opt-in) bleiben unverändert. `mask_selectors` greift
  weiter für Screenshots.

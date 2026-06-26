# AutoShorts V4 (Loop Engineering)

## Was ist das

Human-on-the-loop Shorts-Funnel: Thema rein → KI-Skript + Storyboard → Review → Render (Edge-TTS, kinetische Captions, virale Übergänge mit SFX, Auto-BGM mit Ducking) → Review → Publish auf YouTube, TikTok und Instagram.
Die genutzten MoneyPrinterTurbo-Services (LLM, Edge-TTS, Pexels) sind in V3 eingegliedert (`backend/vendor/mpt/`) — kein Sibling-Repo, kein PYTHONPATH-Hack mehr.
Kostenlos: NASA-Bildarchiv + Cloudflare Workers AI (KI-Bilder) + Pexels (Stock-Video) für Visuals, Edge-TTS (Stimme), Gemini Free-Tier für Text (mit Claude-CLI-Fallback übers Max-Abo).

**V4 „Loop Engineering":** die Pipeline ist eine selbst-verbessernde Schleife — ein Maker/Checker-Verifier bewertet und verbessert Skripte/Ideen, ein per-Kanal-Lern-Gedächtnis (STATE) plus Analyst ziehen Lehren aus der eigenen YouTube-Analytics zurück in die Generierung. Alles opt-in (Settings) und fail-soft; das Discord-Approval bleibt das menschliche Urteils-Gate. Details: `CLAUDE.md` → „Loop-Engine".

## Quickstart

`run.bat` doppelklicken → Dashboard öffnet automatisch auf http://127.0.0.1:8000.
Thema in das Eingabefeld tippen oder „5 Ideen generieren" klicken.
Karten wandern selbstständig durchs Kanban-Board; an Review-Gates stoppen sie und warten auf deine Eingabe.

## Review-Gates

Drei Gates unterbrechen den Vollautomatik-Modus:

| Gate | Wann | Was du tust |
|------|------|-------------|
| **Skript-Review** | Nach KI-Skript-Generierung | Text lesen, ggf. bearbeiten, dann „✓ Rendern" klicken |
| **Video-Review** | Nach Render | Video abspielen, dann „✓ Weiter" oder „✗ Ablehnen" |
| **Publish-Approval** | Vor Veröffentlichung | Titel/Beschreibung/Tags prüfen, dann „🚀 Publish" klicken |

Jedes Gate lässt sich in **Settings** per Toggle deaktivieren. Alle drei aus = Vollautomatik ohne Unterbrechung.

## Einmal-Setup

### Bildquellen (Visuals)

Standard-Reihenfolge (Setting `asset_priority`): **NASA → Cloudflare Workers AI → Pexels** — alle kostenlos, mit automatischem Fallback.

- **NASA** braucht keinen Key; **Pexels** braucht einen kostenlosen Key. Dafür `mpt_config.example.toml` → `secrets/mpt_config.toml` kopieren und `pexels_api_keys` eintragen (alle Felder optional, fail-soft).
- **Cloudflare Workers AI** (KI-Bilder, FLUX.1-schnell) optional: `cloudflare_account_id` + `cloudflare_api_token` in **Settings** eintragen. Ohne Keys wird diese Quelle übersprungen.

### YouTube

1. [Google Cloud Console](https://console.cloud.google.com) → neues Projekt anlegen.
2. **YouTube Data API v3** aktivieren.
3. OAuth-2.0-Client vom Typ **Desktop-Anwendung** erstellen.
4. JSON herunterladen und als `secrets\youtube_client_secret.json` speichern.
5. Beim ersten Publish öffnet sich automatisch der Browser für den einmaligen Login.

Quota: ca. 6 Uploads pro Tag im kostenlosen Tier.

### TikTok

```bat
set PYTHONPATH=.
.venv\Scripts\python.exe -m backend.publishers.tiktok --login
```

Browser öffnet sich → einloggen → ENTER drücken → Session wird gespeichert.

### Instagram

```bat
set PYTHONPATH=.
.venv\Scripts\python.exe -m backend.publishers.instagram --login
```

Gleicher Ablauf wie TikTok.

### Playwright-Browser (einmalig, ist i.d.R. bereits installiert)

```bat
.venv\Scripts\python.exe -m playwright install chromium
```

### Neuen Kanal hinzufügen

Ein Kanal ist eine Kombination aus Definition (`channel.toml`) und convention-benannten Assets. Schritte:

1. **Ordner anlegen:** `resource/channels/<slug>/` erstellen (Vorlage kopieren: `resource/channels/demo/`).
2. **`channel.toml` schreiben:** Kanal-Definition (Vorlage: siehe `resource/channels/demo/channel.toml`). Mindestfelder:
   - `name` — Kanal-Name
   - `niche` — Nischen-Beschreibung
   - `persona` — Sprech-Persona
   - `caption_highlight` — Highlight-Farbe (hex, z.B. `#1CA3C7`)
   - `youtube_token_path`, `youtube_client_secret_path` — Token-Dateipfade
   - `publish_slots` — Liste von Publish-Stunden
3. **Assets ablegen** (GENERISCH benannt, im gleichen Ordner `channels/<slug>/`, alle optional — fehlt → fail-soft):
   - `watermark.png` — Wasserzeichen (oben rechts)
   - `outro.mp4` — Outro-Video (qtrle, 2–3 s, transparent)
   - `mark.png` — Kanal-Logo
   - `plate.png` — Intro-Plate
   - `outro_cta.png` — Call-to-Action-Bild
   - `orb.png`, `scrim.png` — Dekorationselemente (optional, nicht jeder Kanal nutzt alle)
   - `youtube-avatar.png`, `youtube-banner.png` — optional (nur wo gesetzt)
4. **Manifest syncen:** 
   ```bat
   set PYTHONPATH=.
   .venv\Scripts\python.exe -m scripts.add_channel --preset <slug>
   ```
   → lädt `channel.toml` in die DB.
5. **YouTube pro Kanal (einmalig):** Neues Google Cloud Projekt → OAuth-Client → JSON als `secrets\youtube_client_secret_<slug>.json`. Dann:
   ```bat
   set PYTHONPATH=.
   .venv\Scripts\python.exe -m backend.publishers.youtube --login youtube_token_<slug>.json youtube_client_secret_<slug>.json
   ```
   (Die Token- und Secret-Dateinamen müssen mit denen in `channel.toml` übereinstimmen.)

## Troubleshooting

| Problem | Lösung |
|---------|--------|
| Publish-Fehler | Screenshot unter `storage\publish_error_<plattform>.png`; Karte zeigt Fehlermeldung; Retry-Button überspringt bereits erfolgreiche Plattformen |
| Asset-Quelle fällt aus | Router springt automatisch zur nächsten Quelle laut `asset_priority`; leeres Cloudflare-Token = Quelle wird übersprungen |
| YouTube `quotaExceeded` | Tageslimit (ca. 6 Uploads) erreicht; morgen erneut versuchen |
| Item hängt in Rendering | Backend-Konsole zeigt Worker-Log mit Details |
| Backend startet nicht | `run.bat` neu starten; Port 8000 ggf. bereits belegt |

## Tests

```bat
set PYTHONPATH=.
.venv\Scripts\python.exe -m pytest tests\ -v
```

## Abhängigkeiten (Neu: Keyword-Popups)

`requirements.txt` enthält seit dem Popup-Feature:

- **`moviepy>=2.0`** — Bounce-Clip-Rendering + Outro-Mark-Animation
- **`Pillow>=10`** — Sticker-Card-Generierung, Emoji-PNG-Compositing

## Attributionen

- **MoneyPrinterTurbo** — die eingegliederten Engine-Services unter `backend/vendor/mpt/` (LLM-, Edge-TTS- und Stock-Material-Clients) stammen aus [MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo), lizenziert unter **MIT**.
- **Twemoji** — Emoji-Assets für Keyword-Popups stammen von [Twemoji](https://github.com/twitter/twemoji) (Twitter/X), lizenziert unter **CC-BY-4.0**. Bezug via jsDelivr-CDN; gecacht in `data/twemoji_cache/`. Copyrighthinweis: © 2019 Twitter, Inc. and other contributors, CC-BY-4.0 (<https://creativecommons.org/licenses/by/4.0/>).

## Lizenz

[MIT](LICENSE) © fourfifty production. Enthält MIT-lizenzierten Code aus MoneyPrinterTurbo (siehe `LICENSE` → Third-party notices).

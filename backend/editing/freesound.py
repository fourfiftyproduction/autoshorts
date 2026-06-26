"""Freesound APIv2 SFX-Quelle (gratis, grosse Bibliothek).

Wir nutzen NUR Token-Auth + die Preview-MP3s (preview-hq-mp3). Damit entfaellt
der OAuth2-Browser-Flow (der nur fuer Originaldateien noetig waere). Token holen:
https://freesound.org/apiv2/apply/ -> Key nach secrets/freesound_api_key.txt
(oder Env FREESOUND_API_KEY / settings.json "freesound_api_key").

Kommerz-Sicherheit: standardmaessig nur CC0 ("Creative Commons 0", keine
Attribution noetig). Sortiert nach Downloads -> bewaehrte/populaere Sounds.
"""
import os
from pathlib import Path

import httpx
from loguru import logger

from backend import settings as cfg
from backend.settings import ROOT, SECRETS_DIR

API = "https://freesound.org/apiv2"
KEY_FILE = SECRETS_DIR / "freesound_api_key.txt"


def api_key() -> str:
    """Token aus Env > secrets-Datei > settings.json. Leerer String wenn keiner."""
    k = os.environ.get("FREESOUND_API_KEY", "").strip()
    if k:
        return k
    if KEY_FILE.exists():
        k = KEY_FILE.read_text(encoding="utf-8").strip()
        if k:
            return k
    return str(cfg.load_settings().get("freesound_api_key", "") or "").strip()


def search(query: str, key: str, max_dur: float = 4.0,
           license_filter: str = 'license:"Creative Commons 0"',
           top: int = 1) -> list[dict]:
    """Textsuche, gefiltert auf kurze Clips + Lizenz, sortiert nach Downloads."""
    flt = f'{license_filter} duration:[0.1 TO {max_dur}]'
    r = httpx.get(
        f"{API}/search/text/",
        params={"query": query, "filter": flt, "sort": "downloads_desc",
                "page_size": top, "token": key,
                "fields": "id,name,previews,license,duration,num_downloads"},
        timeout=30)
    r.raise_for_status()
    return r.json().get("results", [])


def download_preview(sound: dict, dest: Path, key: str) -> bool:
    """Laedt die hq-mp3-Preview eines Suchtreffers nach dest. True bei Erfolg."""
    url = (sound.get("previews") or {}).get("preview-hq-mp3")
    if not url:
        return False
    r = httpx.get(url, headers={"Authorization": f"Token {key}"},
                  timeout=60, follow_redirects=True)
    if r.status_code != 200 or len(r.content) < 1000:
        # Manche Previews sind ohne Auth erreichbar -> ein Retry ohne Header.
        r = httpx.get(url, timeout=60, follow_redirects=True)
    if r.status_code == 200 and len(r.content) > 1000:
        dest.write_bytes(r.content)
        return True
    logger.warning(f"freesound preview download failed: {sound.get('id')} "
                   f"status={r.status_code}")
    return False


def fetch(query: str, dest: Path, key: str | None = None,
          max_dur: float = 4.0) -> bool:
    """Top-CC0-Treffer fuer query nach dest (mp3) laden. Fail-soft -> False."""
    key = key or api_key()
    if not key:
        return False
    try:
        hits = search(query, key, max_dur=max_dur, top=1)
        if not hits:
            logger.info(f"freesound: no CC0 hit for '{query}'")
            return False
        ok = download_preview(hits[0], dest, key)
        if ok:
            logger.info(f"freesound: '{query}' -> {dest.name} "
                        f"(id={hits[0]['id']}, {hits[0].get('num_downloads')} dl)")
        return ok
    except Exception as e:
        logger.warning(f"freesound fetch '{query}' failed: {e}")
        return False

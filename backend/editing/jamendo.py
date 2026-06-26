"""Jamendo APIv3 Musik-Quelle (gratis, ~500k Tracks, mood/genre-Tags).

Nur reines CC-BY einbrennen (NC/ND/SA verworfen): kommerziell ok MIT Attribution.
Client-Id holen: https://devportal.jamendo.com -> secrets/jamendo_client_id.txt
(oder Env JAMENDO_CLIENT_ID / settings.json "jamendo_client_id").
"""
import json
import os
import shutil
from pathlib import Path

import httpx
from loguru import logger

from backend import settings as cfg
from backend.settings import ROOT, SECRETS_DIR

API = "https://api.jamendo.com/v3.0/tracks/"
KEY_FILE = SECRETS_DIR / "jamendo_client_id.txt"
CACHE_DIR = ROOT / "data" / "music_cache"


def api_key() -> str:
    """Client-Id aus Env > secrets-Datei > settings.json. Leer wenn keiner."""
    k = os.environ.get("JAMENDO_CLIENT_ID", "").strip()
    if k:
        return k
    if KEY_FILE.exists():
        k = KEY_FILE.read_text(encoding="utf-8").strip()
        if k:
            return k
    return str(cfg.load_settings().get("jamendo_client_id", "") or "").strip()


def _is_cc_by(license_ccurl: str) -> bool:
    """True nur fuer reines CC-BY (nicht by-nc/by-nd/by-sa)."""
    u = (license_ccurl or "").lower()
    return "/licenses/by/" in u


def _slug(mood: str) -> str:
    return "".join(c if c.isalnum() else "-" for c in mood.lower()).strip("-") or "default"


def search(mood: str, key: str, top: int = 5) -> list[dict]:
    """Instrumental-Tracks per fuzzytags=<mood>, nach Popularitaet sortiert."""
    r = httpx.get(API, params={
        "client_id": key, "format": "json", "limit": top,
        "fuzzytags": mood, "vocalinstrumental": "instrumental",
        "audiodownload_allowed": "true", "order": "popularity_total_desc",
        "audiodlformat": "mp32", "include": "musicinfo licenses",
    }, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Jamendo API error {r.status_code}")
    return r.json().get("results", [])


def fetch(mood: str, dest: Path, key: str | None = None) -> dict | None:
    """Top-CC-BY-Treffer fuer mood nach dest (mp3). Cache pro Mood. Fail-soft -> None.
    Erfolg: {"track","artist","license"}."""
    key = key or api_key()
    if not key:
        return None
    cached_mp3 = CACHE_DIR / f"{_slug(mood)}.mp3"
    cached_json = CACHE_DIR / f"{_slug(mood)}.json"
    if cached_mp3.exists() and cached_json.exists():
        shutil.copyfile(cached_mp3, dest)
        return json.loads(cached_json.read_text(encoding="utf-8"))
    try:
        for hit in search(mood, key):
            if not _is_cc_by(hit.get("license_ccurl", "")):
                continue
            url = hit.get("audiodownload")
            if not url:
                continue
            rr = httpx.get(url, timeout=60, follow_redirects=True)
            if rr.status_code != 200 or len(rr.content) < 1000:
                continue
            credit = {"track": hit.get("name", ""), "artist": hit.get("artist_name", ""),
                      "license": "CC BY"}
            dest.write_bytes(rr.content)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(dest, cached_mp3)
            cached_json.write_text(json.dumps(credit), encoding="utf-8")
            logger.info(f"jamendo: '{mood}' -> {credit['track']} by {credit['artist']}")
            return credit
        logger.info(f"jamendo: no CC-BY instrumental hit for '{mood}'")
        return None
    except Exception as e:
        logger.warning(f"jamendo fetch '{mood}' failed: {e}")
        return None

"""SFX-Pack nach resource/sfx/ laden. Pairing Transition -> Sound.

Quelle 1 (bevorzugt): Freesound APIv2 -> grosse Bibliothek, CC0, nach Downloads
sortiert = bewaehrte/populaere Sounds. Braucht nur einen Gratis-API-Key
(siehe backend/editing/freesound.py). Quelle 2 (Fallback): feste Mixkit-WAVs
(Free License, kommerziell ok), falls kein Key/Netz -> kein Regress.
"""
from pathlib import Path

import httpx
from loguru import logger

from backend.editing import freesound
from backend.settings import ROOT

SFX_DIR = ROOT / "resource" / "sfx"

# Freesound-Suchbegriffe je Slot (CC0, kurz, nach Downloads sortiert).
QUERIES = {
    "whoosh": "whoosh transition",
    "whoosh2": "swoosh swipe",
    "glitch": "glitch digital",
    "impact": "impact boom hit",
    "riser": "riser build up",
    "pop": "pop ui click bubble",
}

# Fallback-Quelle, falls Freesound nicht verfuegbar.
PACK = {
    "whoosh": "https://assets.mixkit.co/active_storage/sfx/2568/2568.wav",
    "whoosh2": "https://assets.mixkit.co/active_storage/sfx/2569/2569.wav",
    "glitch": "https://assets.mixkit.co/active_storage/sfx/2580/2580.wav",
    "impact": "https://assets.mixkit.co/active_storage/sfx/2783/2783.wav",
    "riser": "https://assets.mixkit.co/active_storage/sfx/2575/2575.wav",
    "pop": "https://assets.mixkit.co/active_storage/sfx/2358/2358.wav",
}

PAIRING = {
    "whip_pan": "whoosh",
    "whip_pan_r": "whoosh2",
    "glitch": "glitch",
    "flash": "impact",
    "luma_wipe": "whoosh",
    "slice": "riser",
}


def _mixkit(name: str, dest: Path) -> bool:
    """Fallback-Download einer festen Mixkit-WAV. True bei Erfolg."""
    url = PACK.get(name)
    if not url:
        return False
    try:
        r = httpx.get(url, timeout=60, follow_redirects=True)
        if r.status_code == 200 and len(r.content) > 1000:
            dest.write_bytes(r.content)
            return True
    except Exception as e:
        logger.warning(f"sfx mixkit download {name} failed: {e}")
    return False


def ensure_pack() -> dict:
    """Laedt fehlende SFX. Gibt {name: pfad} fuer vorhandene zurueck.
    Pro Slot: Freesound-CC0 (.mp3) bevorzugt, sonst Mixkit (.wav). Schon
    vorhandene Dateien (egal welche Quelle) werden wiederverwendet."""
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    key = freesound.api_key()
    have = {}
    for name in PACK:
        fs_path = SFX_DIR / f"{name}.mp3"
        mk_path = SFX_DIR / f"{name}.wav"
        # Schon vorhanden? Freesound-mp3 zuerst, dann Mixkit-wav.
        if fs_path.exists():
            have[name] = str(fs_path); continue
        if mk_path.exists():
            have[name] = str(mk_path); continue
        # Neu laden: Freesound (wenn Key), sonst Mixkit.
        if key and freesound.fetch(QUERIES.get(name, name), fs_path, key=key):
            have[name] = str(fs_path); continue
        if _mixkit(name, mk_path):
            have[name] = str(mk_path)
    return have


def for_transition(transition_name: str, available: dict):
    return available.get(PAIRING.get(transition_name, ""))

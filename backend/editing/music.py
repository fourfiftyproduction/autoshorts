import random

from backend import settings as cfg
from backend.editing import jamendo
from backend.settings import ROOT

SONG_DIR = ROOT / "resource" / "songs"   # 29-Song CC-Pool, in V3 eingegliedert (war MPT/resource/songs)
MUSIC_TMP = ROOT / "data" / "music_tmp"   # Ziel fuer frisch gefetchte Jamendo-mp3


def _pool(seed):
    songs = sorted(SONG_DIR.glob("*.mp3")) if SONG_DIR.exists() else []
    if not songs:
        return None
    return str(random.Random(seed).choice(songs))


def pick_bgm(seed=None, mood: str | None = None):
    """(bgm_path, credit). mood + music_source=jamendo + Key -> Jamendo (cached),
    sonst / bei jedem Fehler -> Random-29-Pool (credit=None). Fail-soft."""
    source = cfg.load_settings().get("music_source", "jamendo")
    if mood and source == "jamendo" and jamendo.api_key():
        MUSIC_TMP.mkdir(parents=True, exist_ok=True)
        dest = MUSIC_TMP / f"{jamendo._slug(mood)}.mp3"
        credit = jamendo.fetch(mood, dest)
        if credit:
            return str(dest), credit
    return _pool(seed), None

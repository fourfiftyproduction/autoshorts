import json
from pathlib import Path

from backend import channels
from backend import settings as cfg
from backend.db import get_session
from backend.editing import compose as compose_mod
from backend.editing import popups as popups_mod
from backend.editing.captions import words_from_submaker, write_ass
from backend.editing.music import pick_bgm
from backend.editing.sfx import ensure_pack
from backend.models import Channel, State, VideoItem
from backend.pipeline.assets import fetch_clip, route_priority, is_no_photo, prioritize, take_credits
from backend.settings import STORAGE_DIR

_build_popups = popups_mod.build_popups


VOICE_RATE = 1.08  # leicht schneller = mehr Energie/Retention, noch klar verstaendlich


def _tts(text: str, voice_name: str, voice_file: str) -> list:
    from backend.vendor.mpt.services.voice import ensure_legacy_submaker_fields, tts
    sm = tts(text=text, voice_name=voice_name, voice_rate=VOICE_RATE, voice_file=voice_file)
    if sm is None:
        raise RuntimeError("TTS failed (SubMaker is None)")
    return words_from_submaker(ensure_legacy_submaker_fields(sm))


def _fetch_assets(scenes: list, out_dir: str, priority: list, style: str = "",
                  cta_generative: bool = False) -> list:
    """Pro Szene Quelle waehlen -> Bild passend zum Text.
    LLM-Feld `source` ("stock"=reales Motiv / "generative"=ungewoehnlich/abstrakt)
    steuert NASA-Echtmaterial vs. generativ/Stock; ohne Feld klassifiziert
    `route_priority` per Stichwort. Stummer Fallback ueber die ganze Kette.
    `cta_generative` -> die LETZTE (CTA-)Szene generativ erzwingen (frische Vista)."""
    no_nasa = [p for p in priority if p != "nasa"]
    nasa_tail = (["nasa"] if "nasa" in priority else [])
    clips = []
    last_idx = len(scenes) - 1
    for idx, scene in enumerate(scenes):
        shot = scene.get("shot") or scene.get("text", "")
        text = scene.get("text", "")
        query = scene.get("query") or None   # kurze Keyword-Query fuer Stock-Quellen
        src = (scene.get("source") or "").lower()
        if cta_generative and idx == last_idx:
            # CTA-Schluss-Szene bewusst GENERATIV: frische, scharfe Vista statt eines
            # deterministisch recycelten NASA/Stock-Treffers (sonst zeigt der Kanal vor
            # dem Outro IMMER dasselbe, verpixelte Bild). Fail-soft auf Stock.
            prio = prioritize(priority, prefer_generative=True)
        elif is_no_photo(shot, text):   # nicht fotografierbar (black hole etc.) -> flux zuerst
            prio = prioritize(no_nasa + nasa_tail, prefer_generative=True)
        elif src == "generative":     # Action/abstrakt -> flux zuerst, Stock nur als Fallback
            prio = prioritize(priority, prefer_generative=True)
        elif src == "stock":          # stabiles Motiv zuerst; NASA nur wenn der Kanal sie nutzt
            prio = (["nasa"] + no_nasa) if "nasa" in priority else priority
        else:                         # kein Feld -> inhaltsbasiert klassifizieren
            prio = route_priority(shot, text, priority)
        seconds = 5
        path = fetch_clip(shot, out_dir, seconds, prio, style=style, query=query)
        clips.append((path, float(seconds)))
    return clips


_compose = compose_mod.compose
_ensure_sfx = ensure_pack


def run(item: VideoItem) -> str:
    out_dir = Path(STORAGE_DIR) / str(item.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    with get_session() as s:
        ch = s.get(Channel, item.channel_id)
        conf = ch.config() if ch else (cfg.load_settings().get("brand", {}) or {})
    voice_name = conf.get("voice_name") or "en-US-BrianMultilingualNeural-Male"

    voice_path = str(out_dir / "voice.mp3")
    words = _tts(item.script, voice_name, voice_path)
    voice_len = words[-1][2] if words else 30.0

    ass_path = str(out_dir / "captions.ass")
    write_ass(words, ass_path,
              font=conf.get("caption_font") or None,
              highlight=conf.get("caption_highlight") or None)

    scenes = json.loads(item.storyboard_json)
    priority = conf.get("asset_priority") or cfg.load_settings()["asset_priority"]
    clips = _fetch_assets(scenes, str(out_dir), priority,
                          style=conf.get("image_style") or "",
                          cta_generative=bool(conf.get("cta_generative")))

    # Clip-Dauern gleichmaessig an Voice-Laenge anpassen. xfade-Overlaps kuerzen
    # die Gesamtlaenge um Summe der Transition-Dauern -> Budget einrechnen, sonst
    # endet das Video vor der Voice und der Outro schneidet den letzten Satz ab.
    from backend.editing import transitions as tr
    n = len(clips)
    overlap_budget = (n - 1) * tr.MAX_DURATION if n > 1 else 0.0
    per = max(3.0, (voice_len + overlap_budget) / n) if clips else voice_len
    clips = [(p, per) for p, _ in clips]

    settings = cfg.load_settings()
    popup_specs = []
    if conf.get("popups_enabled", settings.get("popups_enabled", True)):
        try:
            popup_specs = _build_popups(
                scenes=scenes, words=words, clips=clips, out_dir=str(out_dir),
                conf=conf, cache_dir=str(Path(cfg.DATA_DIR) / "twemoji_cache"),
                max_popups=conf.get("popups_max", settings.get("popups_max", 6)))
        except Exception as e:
            from loguru import logger
            logger.warning(f"build_popups failed, rendering without popups: {e}")
            popup_specs = []

    # Pflicht-Credits einsammeln (nach Asset-Fetch): Wikimedia CC-BY-Bilder haben sie
    # via assets.record_credit hinterlegt. Emoji-Popups nutzen Noto (Apache-2.0, kein
    # Credit) mit Twemoji (CC BY 4.0) als Fallback -> Emoji-Credit nur wenn Popups da.
    credits = take_credits(str(out_dir))
    if popup_specs:
        credits.append("Emoji: Noto Emoji (Apache-2.0) & Twemoji (CC BY 4.0)")
    item.asset_credits = json.dumps(credits)

    bgm_path, music_credit = pick_bgm(seed=item.id, mood=item.music_mood or None)
    if music_credit:
        item.music_credit = f"{music_credit['track']}|{music_credit['artist']}"

    # Per-Kanal-Assets ueber den Resolver aufloesen (slug -> resource/channels/<slug>/).
    slug = ch.slug if ch else ""
    body = str(out_dir / "body.mp4")
    wm = channels.asset(slug, "watermark")
    _compose(clips=clips, voice_path=voice_path, ass_path=ass_path,
             out_path=body, bgm_path=bgm_path,
             sfx_map=_ensure_sfx(), seed=item.id or 0,
             watermark_path=wm or compose_mod.WATERMARK_PATH,
             popups=popup_specs)

    # Kanalspezifischen Outro anhaengen -> final.mp4 (fehlt -> append_outro fail-soft).
    final = str(out_dir / "final.mp4")
    outro = channels.asset(slug, "outro")
    if outro:
        compose_mod.append_outro(body, final, outro_path=outro)
    else:
        compose_mod.append_outro(body, final)
    item.video_path = final
    return State.RENDERED

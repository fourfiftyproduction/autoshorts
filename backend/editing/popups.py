"""Schlüsselwort-Popups: vom Storyboard-`popup`-Feld zum overlaybaren Bounce-Clip.

Pro Szene 0-1 smart vom LLM gepicktes Wort -> passendes Bild (Emoji oder
Foto-Sticker) poppt synced zum gesprochenen Wort ein. Alles fail-soft: jede
Stufe darf None liefern -> Popup entfällt, Render läuft weiter.
"""
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFilter
from loguru import logger


@dataclass
class PopupSpec:
    clip_path: str   # transparenter Clip (qtrle .mov) mit gebackenem Bounce
    start_s: float
    end_s: float
    x: int           # Overlay-Top-Left X im 1080x1920-Frame
    y: int           # Overlay-Top-Left Y


def normalize_word(s: str) -> str:
    """Lowercase, alles außer a-z0-9 raus (für robustes Wort-Matching)."""
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def match_time(word, words, win_start, win_end):
    """Erstes Vorkommen von `word` (normalisiert) im Zeitfenster -> start_s, sonst None.
    `words`: [(wort, start_s, end_s)] aus captions.words_from_submaker."""
    target = normalize_word(word)
    if not target:
        return None
    for w, start, _end in words:
        if normalize_word(w) == target and win_start <= start <= win_end:
            return float(start)
    return None


def sticker_card(img_path, out_path, width=388, radius=36, border=10):
    """Foto -> runde Sticker-Card (weißer Rand + weicher Schatten), RGBA-PNG.
    Kein Background-Removal — der Card-Look ist gewollt. None bei Fehler (fail-soft)."""
    try:
        photo = Image.open(img_path).convert("RGB")
        # Cover-Crop auf Quadrat, dann auf Zielbreite skalieren.
        side = min(photo.size)
        left = (photo.width - side) // 2
        top = (photo.height - side) // 2
        photo = photo.crop((left, top, left + side, top + side)).resize((width, width))

        # Runde Maske
        mask = Image.new("L", (width, width), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, width - 1, width - 1], radius, fill=255)

        # Weiße Card-Platte (etwas größer = Rand), runde Ecken
        pad = border
        card_w = width + 2 * pad
        card = Image.new("RGBA", (card_w, card_w), (0, 0, 0, 0))
        plate_mask = Image.new("L", (card_w, card_w), 0)
        ImageDraw.Draw(plate_mask).rounded_rectangle(
            [0, 0, card_w - 1, card_w - 1], radius + pad, fill=255)
        white = Image.new("RGBA", (card_w, card_w), (255, 255, 255, 255))
        card.paste(white, (0, 0), plate_mask)
        card.paste(photo, (pad, pad), mask)

        # Weicher Schatten: Card-Alpha blurren, dunkel, hinterlegen
        shadow = Image.new("RGBA", (card_w + 40, card_w + 40), (0, 0, 0, 0))
        sh_alpha = Image.new("L", shadow.size, 0)
        ImageDraw.Draw(sh_alpha).rounded_rectangle(
            [20, 24, card_w + 16, card_w + 20], radius + pad, fill=150)
        sh_alpha = sh_alpha.filter(ImageFilter.GaussianBlur(12))
        shadow.putalpha(sh_alpha)
        shadow.paste(card, (20, 16), card)
        # Crop zurück auf gewünschte Zielbreite (um Schatten-Bleed an den Rändern zu schneiden)
        final = shadow.crop((20, 16, 20 + width, 16 + width))
        # Threshold: Ecken auf exakt 0 setzen für saubere Transparenz
        alpha = final.split()[3]
        alpha = alpha.point(lambda x: 0 if x < 10 else x)
        final.putalpha(alpha)
        final.save(out_path)
        return out_path
    except Exception as e:
        logger.warning(f"sticker_card failed for {img_path}: {e}")
        return None


POP_IN = 0.2
POP_OUT = 0.15


def _ease_out_back(p: float) -> float:
    """Overshoot-Easing 0->1 mit kurzem Überschwingen (Bounce-Gefühl)."""
    c1, c3 = 1.70158, 2.70158
    p1 = p - 1.0
    return 1.0 + c3 * p1 * p1 * p1 + c1 * p1 * p1


def render_popup_clip(asset_png, out_path, hold=0.9, box=470):
    """Asset-PNG -> transparenter qtrle-.mov mit gebackenem Bounce.
    Asset wird ZUERST auf eine feste Ziel-Breite gebracht (unabhaengig von der
    Quell-Aufloesung -> Popups konsistent gross, 72px-Twemoji nicht mehr winzig),
    DANN der Bounce relativ dazu: Scale 0->110%->100% (ease-out-back) rein, Hold,
    Scale+Fade raus. `box`: Kantenlaenge der quadratischen Buehne. None bei Fehler."""
    try:
        from moviepy import ImageClip, CompositeVideoClip
        dur = POP_IN + hold + POP_OUT
        target = int(box * 0.86)   # Asset-Grundbreite in der Buehne (~404px)

        def scale_fn(t):
            # Floor 0.05 -> auch bei target=404 nie ein 0-Pixel-Frame (MoviePy crasht sonst).
            if t < POP_IN:
                return max(0.05, 1.10 * _ease_out_back(t / POP_IN))
            if t < POP_IN + hold:
                return 1.0
            k = (t - POP_IN - hold) / POP_OUT
            return max(0.05, 1.0 - 0.25 * k)

        base = (ImageClip(asset_png, transparent=True)
                .resized(width=target)       # erst auf einheitliche Groesse
                .with_duration(dur)
                .resized(scale_fn)            # dann Bounce relativ dazu
                .with_position("center"))
        stage = (CompositeVideoClip([base], size=(box, box), bg_color=None)
                 .with_duration(dur).with_fps(30))
        # qtrle = verlustfreies RGBA in .mov -> ffmpeg-overlay-tauglich mit Alpha.
        stage.write_videofile(out_path, codec="qtrle", fps=30,
                              logger=None, audio=False)
        return out_path
    except Exception as e:
        logger.warning(f"render_popup_clip failed for {asset_png}: {e}")
        return None


# Safe-Zone: oberes Mittelband, abwechselnd leicht links/rechts der Mitte.
_W, _H = 1080, 1920
_POPUP_W = 470                 # = box aus render_popup_clip
_Y_BAND = int(_H * 0.26)       # ~500px: über den Captions (~70%), unter dem Rand
_X_SHIFT = 150


def _fetch_photo(value, out_dir, conf):
    """Foto-Frame über den bestehenden Asset-Router. None bei Fehler (fail-soft)."""
    try:
        from backend.pipeline.assets import fetch_clip, route_priority
        priority = conf.get("asset_priority") or ["nasa", "cloudflare", "pexels"]
        prio = route_priority(value, value, priority)
        clip = fetch_clip(value, out_dir, 2, prio, style=conf.get("image_style") or "")
        # ersten Frame als JPG ziehen
        from backend.ffmpeg_util import get_ffmpeg
        import subprocess
        frame = str(Path(out_dir) / f"popup_src_{normalize_word(value)}.jpg")
        subprocess.run([get_ffmpeg(), "-y", "-i", clip, "-frames:v", "1", frame],
                       capture_output=True, text=True, timeout=60)
        return frame if Path(frame).exists() else None
    except Exception as e:
        logger.warning(f"_fetch_photo failed for {value!r}: {e}")
        return None


def build_popups(scenes, words, clips, out_dir, conf, cache_dir,
                 max_popups=6, min_gap=1.5):
    """Storyboard-`popup`-Felder -> [PopupSpec]. Pro Szene 0-1 Popup, gematcht an
    die TTS-Wort-Zeitstempel, Asset über Emoji/Foto-Router, als Bounce-Clip
    gerendert. Dichte-Cap (max_popups, min_gap). Komplett fail-soft."""
    specs = []
    elapsed = 0.0
    last_start = -1e9
    for idx, scene in enumerate(scenes):
        per = clips[idx][1] if idx < len(clips) else 0.0
        win_start, win_end = elapsed, elapsed + per
        elapsed = win_end
        popup = scene.get("popup")
        if not popup or len(specs) >= max_popups:
            continue
        start = match_time(popup.get("word", ""), words, win_start, win_end)
        if start is None or (start - last_start) < min_gap:
            continue
        # Asset auflösen
        asset = None
        if popup.get("kind") == "emoji":
            asset = resolve_emoji(popup.get("value", ""), cache_dir)
        elif popup.get("kind") == "photo":
            raw = _fetch_photo(popup.get("value", ""), out_dir, conf)
            if raw:
                card = str(Path(out_dir) / f"popup_card_{len(specs)}.png")
                asset = sticker_card(raw, card)
        if not asset:
            continue
        # Bounce-Clip rendern
        hold = max(0.5, min(0.9, win_end - start - POP_IN))
        clip_path = str(Path(out_dir) / f"popup_{len(specs)}.mov")
        if not render_popup_clip(asset, clip_path, hold=hold, box=_POPUP_W):
            continue
        # Platzierung: abwechselnd links/rechts der Mitte
        side = -1 if len(specs) % 2 == 0 else 1
        x = (_W - _POPUP_W) // 2 + side * _X_SHIFT
        y = _Y_BAND
        end = start + POP_IN + hold + POP_OUT
        specs.append(PopupSpec(clip_path=clip_path, start_s=start, end_s=end, x=x, y=y))
        last_start = start
    return specs


# Emoji-Quellen, beste Auflösung zuerst. Popups werden auf ~470px Bühne skaliert
# -> Twemoji (nur 72x72) sah hochskaliert matschig aus. Noto Emoji liefert 512px
# (Apache-2.0, keine Attribution nötig) -> crisp bei 1:1. Twemoji (CC-BY-4.0) bleibt
# Fallback, falls Noto ein Zeichen nicht hat. Beide via jsDelivr, Versionen gepinnt.
_NOTO_BASE = "https://cdn.jsdelivr.net/gh/googlefonts/noto-emoji@v2.047/png/512/"
_TWEMOJI_BASE = "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _emoji_codepoints(char: str) -> list[str]:
    """Emoji-Zeichen -> Liste Hex-Codepoints (ohne VS-16-Selektor)."""
    return [f"{ord(c):x}" for c in char if ord(c) != 0xFE0F]


def _fetch_png(url: str, dest: Path) -> str | None:
    """PNG laden + Magic validieren bevor cachen (CDN-Fehlerseiten sind HTML ->
    sonst als korrupte Bilddatei gecacht, PIL/ffmpeg crashen später). None = miss."""
    try:
        r = httpx.get(url, timeout=30, follow_redirects=True)
        if r.status_code == 200 and r.content[:8] == _PNG_MAGIC:
            dest.write_bytes(r.content)
            return str(dest)
    except Exception as e:
        logger.warning(f"_fetch_png failed for {url}: {e}")
    return None


def resolve_emoji(char, cache_dir):
    """Emoji-Zeichen -> lokaler PNG-Pfad (gecacht), Noto-512 bevorzugt, Twemoji-72
    Fallback. None bei Fehler (fail-soft)."""
    cps = _emoji_codepoints(char)
    if not cps:
        return None
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    # Noto: emoji_u<cp>_<cp>.png (512px). Twemoji: <cp>-<cp>.png (72px).
    noto_dest = cache / f"noto_emoji_u{'_'.join(cps)}.png"
    if noto_dest.exists():
        return str(noto_dest)
    twe_dest = cache / f"{'-'.join(cps)}.png"
    if twe_dest.exists():
        return str(twe_dest)
    return (_fetch_png(_NOTO_BASE + f"emoji_u{'_'.join(cps)}.png", noto_dest)
            or _fetch_png(_TWEMOJI_BASE + f"{'-'.join(cps)}.png", twe_dest))

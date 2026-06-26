"""Quellen-Router. Jede Source: (shot, out_dir, seconds) -> lokaler mp4-Pfad.
Wirft SourceUnavailable bei Quota/Timeout/keinem Treffer -> naechste Quelle."""
import base64
import hashlib
import re
import subprocess
import time
from pathlib import Path

import httpx
from loguru import logger

from backend import settings as cfg
from backend.ffmpeg_util import get_ffmpeg


class SourceUnavailable(Exception):
    pass


class AllSourcesFailed(Exception):
    pass


# Asset-Attribution-Sammler: Quellen mit Attributionspflicht (z.B. Wikimedia CC BY)
# tragen pro Item-`out_dir` ihren Pflicht-Credit ein; render holt sie nach dem Fetch
# ab (take_credits) -> VideoItem.asset_credits -> publishmeta -> Caption.
_ASSET_CREDITS: dict[str, list[str]] = {}


def record_credit(out_dir: str, text: str) -> None:
    if text:
        lst = _ASSET_CREDITS.setdefault(str(out_dir), [])
        if text not in lst:
            lst.append(text)


def take_credits(out_dir: str) -> list[str]:
    """Gesammelte Credits dieses out_dir zurueckgeben UND leeren (einmalig je Render)."""
    return _ASSET_CREDITS.pop(str(out_dir), [])


def _wiki_attribution(extmeta: dict):
    """(allowed, credit_or_None) aus Wikimedia `extmetadata`.
    Erlaubt NUR kommerziell-frei OHNE ShareAlike: Public Domain / CC0 / CC BY.
    Lehnt CC BY-SA / -NC / -ND / GFDL / fair-use / unbekannt ab -> Bild wird
    uebersprungen (fail-soft auf naechste Quelle). PD/CC0 brauchen keinen Credit;
    CC BY MUSS den Autor nennen."""
    def _v(k: str) -> str:
        return str((extmeta.get(k) or {}).get("value", "")).strip()

    lic = (_v("License") or _v("LicenseShortName")).lower()
    short = _v("LicenseShortName") or _v("License")
    is_pd = ("cc0" in lic or "publicdomain" in lic or "public domain" in lic
             or lic in ("pd", "no restrictions") or lic.startswith("pd"))
    is_by = (("cc-by" in lic or "cc by" in lic)
             and not any(x in lic for x in ("-sa", " sa", "-nc", " nc", "-nd", " nd")))
    if not (is_pd or is_by):
        return False, None
    if is_pd:
        return True, None
    artist = re.sub(r"<[^>]+>", "", _v("Artist"))
    artist = re.sub(r"\s+", " ", artist).strip() or "Wikimedia Commons"
    return True, f'Image: {artist[:80]} ({short or "CC BY"}) — via Wikimedia Commons'


def _kb_variant(seed: int) -> str:
    """zoompan-Bewegungsvariante (deterministisch per seed). Mischung aus
    Zoom-in/-out und Pan-Richtungen -> Hintergründe wirken lebendiger als
    immer nur Zoom-in."""
    variants = [
        # zoom-in zentriert (bisheriges Verhalten)
        "z='1+0.12*on/{f}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'",
        # zoom-in + pan rechts
        "z='1+0.12*on/{f}':x='(iw-iw/zoom)*on/{f}':y='(ih-ih/zoom)/2'",
        # zoom-in + pan links
        "z='1+0.12*on/{f}':x='(iw-iw/zoom)*(1-on/{f})':y='(ih-ih/zoom)/2'",
        # zoom-in + pan hoch
        "z='1+0.12*on/{f}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)*(1-on/{f})'",
        # zoom-OUT zentriert
        "z='1.12-0.12*on/{f}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'",
    ]
    return variants[seed % len(variants)]


def _brightness_eq(img_path: str) -> str:
    """Sehr dunkle Standbilder (Deep-Sea/abstrakt) grenzen an einen leeren Frame
    -> sanfter Helligkeits-Lift, damit das Motiv sichtbar bleibt. Nur wenn die
    mittlere Luminanz unter den Floor faellt; gedeckelt, damit moody-Frames nicht
    ausgewaschen werden. Liefert ein eq-Filter-Praefix (mit Komma) oder ''."""
    try:
        from PIL import Image
        im = Image.open(img_path).convert("L").resize((64, 64))
        px = im.getdata()
        mean = (sum(px) / len(px)) / 255.0
    except Exception:
        return ""
    if mean >= 0.12:
        return ""
    add = min(0.18, 0.16 - mean)   # je dunkler, desto mehr Lift, gedeckelt
    return f"eq=brightness={add:.3f}:gamma=1.25,"


def _ken_burns(img_path: str, out_dir: str, seconds: int) -> str:
    """Standbild -> 1080x1920-Clip mit lebendiger Bewegung (variantenreich), 30 fps."""
    out = Path(img_path).with_suffix(".mp4")
    frames = seconds * 30
    seed = int(hashlib.md5(str(img_path).encode()).hexdigest(), 16)
    motion = _kb_variant(seed).replace("{f}", str(frames))
    vf = (f"{_brightness_eq(img_path)}"
          f"scale=1620:2880:force_original_aspect_ratio=increase,crop=1620:2880,"
          f"zoompan={motion}:d={frames}:s=1080x1920:fps=30")
    p = subprocess.run(
        [get_ffmpeg(), "-y", "-loop", "1", "-i", str(img_path), "-vf", vf,
         "-t", str(seconds), "-pix_fmt", "yuv420p", "-c:v", "libx264", str(out)],
        capture_output=True, text=True)
    if p.returncode != 0:
        raise SourceUnavailable(f"ken-burns ffmpeg: {p.stderr[-300:]}")
    return str(out)


# ---------- Pexels (via MPT) ----------
def _pexels(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    from backend.vendor.mpt.models.schema import VideoAspect
    from backend.vendor.mpt.services.material import save_video, search_videos_pexels
    items = search_videos_pexels(shot, minimum_duration=seconds,
                                 video_aspect=VideoAspect.portrait)
    if not items:
        raise SourceUnavailable(f"pexels: no results for '{shot}'")
    path = save_video(video_url=items[0].url, save_dir=out_dir)
    if not path:
        raise SourceUnavailable("pexels: download failed")
    return path


# ---------- Cloudflare Workers AI: FLUX.1-schnell Bild + Ken-Burns ----------
_CF_MODEL = "@cf/black-forest-labs/flux-1-schnell"


# Default-Bildstil (Space/Kosmos-Channel). Pro-Channel via config_json "image_style"
# überschreibbar (z.B. "deep underwater, bioluminescent" für fourfiftyocean).
_DEFAULT_IMAGE_STYLE = "dramatic cosmic lighting, deep space"


# ---------- Planet-Subject-Lock ----------
# NASA UND flux driften bei "planet"-Szenen zum ikonischen Ring-Planeten (Saturn-Look),
# selbst wenn das Skript einen konkreten (oft ring-losen) Planeten nennt (z.B. Venus).
# Fix: konkreten Planeten erkennen -> flux-Prompt mit echtem Aussehen + Ring-Negativ
# lockern, NASA-Treffer mit FALSCHEM Planeten im Titel verwerfen.
_PLANET_LOOK = {
    "mercury": "the small grey heavily cratered rocky planet Mercury, no rings",
    "venus": "the planet Venus, an unbroken pale yellow-white sphere of thick "
             "sulfuric-acid clouds, no rings, no surface visible",
    "earth": "planet Earth seen from space, blue oceans, white clouds, continents, no rings",
    "mars": "the red rusty desert planet Mars, polar ice caps, no rings",
    "jupiter": "the giant banded orange and cream gas planet Jupiter with the "
               "Great Red Spot, no prominent rings",
    "saturn": "the pale gold gas giant Saturn with broad bright icy rings",
    "uranus": "the featureless pale cyan ice giant Uranus, only faint thin rings",
    "neptune": "the deep blue ice giant Neptune, only faint rings",
    "pluto": "the small icy dwarf planet Pluto with its heart-shaped plain, no rings",
}
# Planeten mit auffaelligen Ringen -> Ring-Negativ NICHT setzen.
_RINGED = {"saturn", "uranus", "neptune", "jupiter"}
_PLANETS = tuple(_PLANET_LOOK)


def detect_planet(*texts: str) -> str | None:
    """Ersten konkret benannten Sonnensystem-Planeten im Text liefern (sonst None).
    Wortgrenzen-Match, damit 'mars' in 'marshal' o.ä. nicht triggert."""
    blob = " ".join(t for t in texts if t).lower()
    for p in _PLANETS:
        if re.search(rf"\b{p}\b", blob):
            return p
    return None


def _planet_flux_lock(shot: str) -> str:
    """Prompt-Zusatz, der flux auf den konkret genannten Planeten festnagelt
    (echtes Aussehen + Ring-Negativ bei ring-losen Planeten). '' wenn keiner."""
    planet = detect_planet(shot)
    if not planet:
        return ""
    lock = f", {_PLANET_LOOK[planet]}"
    if planet not in _RINGED:
        lock += ", absolutely not Saturn, no planetary rings"
    return lock


def _cloudflare(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    s = cfg.load_settings()
    account = s.get("cloudflare_account_id", "")
    token = s.get("cloudflare_api_token", "")
    if not account or not token:
        raise SourceUnavailable("cloudflare: account_id oder api_token fehlt")
    url = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{_CF_MODEL}"
    look = style or _DEFAULT_IMAGE_STYLE
    prompt = (f"{shot}{_planet_flux_lock(shot)}, vertical 9:16 portrait composition, "
              f"cinematic, highly detailed, {look}, photorealistic, "
              f"no people, no human face, no text, no words, no captions")
    try:
        r = httpx.post(url, headers={"Authorization": f"Bearer {token}"},
                       json={"prompt": prompt, "steps": 6}, timeout=120)
        if r.status_code != 200:
            raise SourceUnavailable(f"cloudflare: HTTP {r.status_code} {r.text[:200]}")
        data = r.json()
        b64 = (data.get("result") or {}).get("image")
        if not b64:
            raise SourceUnavailable(f"cloudflare: no image in {r.text[:200]}")
        img = Path(out_dir) / f"cf_{int(time.time()*1000)}.jpg"
        img.write_bytes(base64.b64decode(b64))
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"cloudflare: {e}") from e
    return _ken_burns(str(img), out_dir, seconds)


# ---------- Pollinations.ai: keyless FLUX-Bild + Ken-Burns ----------
# Generative Quelle OHNE API-Key (FLUX ueber pollinations.ai). Dient als fail-soft
# Fallback fuer _cloudflare, wenn dessen Gratis-Tageskontingent (10k "neurons")
# erschoepft ist -> generative Szenen sterben sonst auf einen generischen Stock-Clip.
_POLLINATIONS = "https://image.pollinations.ai/prompt/"


def _pollinations(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    from urllib.parse import quote
    look = style or _DEFAULT_IMAGE_STYLE
    prompt = (f"{shot}{_planet_flux_lock(shot)}, vertical 9:16 portrait composition, "
              f"cinematic, highly detailed, {look}, photorealistic, "
              f"no people, no human face, no text, no words, no captions")
    seed = int(hashlib.md5(shot.encode()).hexdigest(), 16) % 1_000_000
    url = (f"{_POLLINATIONS}{quote(prompt)}"
           f"?width=1080&height=1920&nologo=true&model=flux&seed={seed}")
    try:
        r = httpx.get(url, timeout=120, follow_redirects=True)
        if r.status_code != 200 or not r.content:
            raise SourceUnavailable(f"pollinations: HTTP {r.status_code}")
        # Bei Fehlern liefert Pollinations manchmal eine Text/HTML-Seite statt eines Bildes.
        if "image" not in r.headers.get("content-type", ""):
            raise SourceUnavailable(
                f"pollinations: non-image content-type {r.headers.get('content-type')!r}")
        img = Path(out_dir) / f"poll_{int(time.time()*1000)}.jpg"
        img.write_bytes(r.content)
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError) as e:
        raise SourceUnavailable(f"pollinations: {e}") from e
    return _ken_burns(str(img), out_dir, seconds)


# ---------- Alibaba Tongyi Wanxiang (Wan2.2) Text-to-Image: DashScope async ----------
# Starke generative Quelle (Wan2.2 > FLUX-schnell). Nutzt die NATIVE async Task-API
# (NICHT den OpenAI-kompatiblen LLM-Endpoint): submit -> poll /tasks/{id} -> download
# -> Ken-Burns. Key = der Model-Studio-Key (Setting alibaba_api_key, geteilt mit dem
# LLM-Provider in backend/llm.py). Gratis-Quota, danach kostenpflichtig -> bei
# Quota-Ende/Fehler fail-soft auf cloudflare/pollinations. wan2.2-t2i-flash deckelt
# die Pixelzahl -> 720x1280 (9:16), Ken-Burns skaliert auf 1080x1920 hoch.
_WAN_DEFAULT_BASE = "https://dashscope-intl.aliyuncs.com/api/v1"


def _alibaba_image(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    s = cfg.load_settings()
    key = (s.get("alibaba_api_key") or "").strip()
    if not key:
        raise SourceUnavailable("alibaba_image: kein alibaba_api_key (Setting)")
    base = (s.get("alibaba_image_base_url") or _WAN_DEFAULT_BASE).strip()
    model = (s.get("alibaba_image_model") or "wan2.2-t2i-flash").strip()
    size = (s.get("alibaba_image_size") or "720*1280").strip()
    look = style or _DEFAULT_IMAGE_STYLE
    prompt = (f"{shot}{_planet_flux_lock(shot)}, vertical 9:16 portrait composition, "
              f"cinematic, highly detailed, {look}, photorealistic, "
              f"no people, no human face, no text, no words, no captions")
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        r = httpx.post(f"{base}/services/aigc/text2image/image-synthesis",
                       headers={**h, "X-DashScope-Async": "enable"},
                       json={"model": model, "input": {"prompt": prompt},
                             "parameters": {"size": size, "n": 1}}, timeout=60)
        if r.status_code != 200:
            raise SourceUnavailable(f"alibaba_image: submit HTTP {r.status_code} {r.text[:160]}")
        tid = (r.json().get("output") or {}).get("task_id")
        if not tid:
            raise SourceUnavailable(f"alibaba_image: kein task_id in {r.text[:160]}")
        img_url = None
        deadline = time.time() + 90
        while time.time() < deadline:
            time.sleep(3)
            g = httpx.get(f"{base}/tasks/{tid}", headers=h, timeout=30).json()
            st = (g.get("output") or {}).get("task_status")
            if st == "SUCCEEDED":
                res = (g.get("output") or {}).get("results") or []
                img_url = res[0].get("url") if res else None
                break
            if st in ("FAILED", "UNKNOWN", "CANCELED"):
                raise SourceUnavailable(f"alibaba_image: task {st}")
        if not img_url:
            raise SourceUnavailable("alibaba_image: timeout ohne Ergebnis-URL")
        d = httpx.get(img_url, timeout=60, follow_redirects=True)
        if d.status_code != 200 or not d.content:
            raise SourceUnavailable(f"alibaba_image: download HTTP {d.status_code}")
        img = Path(out_dir) / f"wan_{int(time.time()*1000)}.jpg"
        img.write_bytes(d.content)
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"alibaba_image: {e}") from e
    return _ken_burns(str(img), out_dir, seconds)


# ---------- NASA Image Library (keyless, public domain) + Ken-Burns ----------
_NASA_SEARCH = "https://images-api.nasa.gov/search"

# Metadaten-Begriffe, die ein Standbild als Schaubild/Grafik (statt Foto)
# entlarven -> als B-Roll ungeeignet (eingebrannte Achsen/Labels/Text).
_NASA_INFOGRAPHIC = (
    "diagram", "infographic", "chart", "graph", "timeline", "schematic",
    "cutaway", "comparison", "data plot", "plot of", "map of", "poster",
    "labeled", "labelled", "annotated", "scale of", "illustration of how",
    "spectrum", "light curve", "orbit diagram", "flowchart", "table",
    "(illustration)", "types of", "explainer", "explained", "anatomy",
    "size comparison", "what is a", "how big",
)


def _nasa_rank(url: str) -> int:
    """Beste Aufloesung zuerst: ~orig > ~large > ~medium > Rest."""
    u = url.lower()
    if "~orig" in u:
        return 0
    if "~large" in u:
        return 1
    if "~medium" in u:
        return 2
    return 3


def _nasa_is_infographic(item: dict) -> bool:
    """True, wenn Titel/Beschreibung/Keywords auf ein Schaubild hindeuten."""
    data = (item.get("data") or [{}])[0]
    blob = " ".join([
        str(data.get("title", "")),
        str(data.get("description", "")),
        " ".join(data.get("keywords", []) or []),
    ]).lower()
    return any(term in blob for term in _NASA_INFOGRAPHIC)


def _nasa_download_jpg(item: dict, out_dir: str) -> str | None:
    """Manifest des Items holen, hoechste JPG-Aufloesung laden. None bei Fehlschlag."""
    manifest_url = item.get("href")
    if not manifest_url:
        return None
    try:
        m = httpx.get(manifest_url, timeout=30, follow_redirects=True)
        if m.status_code != 200:
            return None
        jpgs = [u for u in m.json()
                if isinstance(u, str) and u.lower().endswith((".jpg", ".jpeg"))]
        if not jpgs:
            return None
        best = sorted(jpgs, key=_nasa_rank)[0]
        d = httpx.get(best, timeout=60, follow_redirects=True)
        if d.status_code != 200 or not d.content:
            return None
        img = Path(out_dir) / f"nasa_{int(time.time()*1000)}.jpg"
        img.write_bytes(d.content)
        return str(img)
    except (httpx.HTTPError, ValueError, KeyError):
        return None


def _nasa(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    """Echtes Weltraum-Bildmaterial (Hubble/JWST/Apollo etc.), gemeinfrei.
    Ueberspringt Schaubilder/Grafiken, nimmt das erste echte Foto, laedt die
    hoechste JPG-Aufloesung, dann Ken-Burns. Kein API-Key noetig."""
    try:
        r = httpx.get(_NASA_SEARCH, params={"q": shot, "media_type": "image"},
                      timeout=30, follow_redirects=True)
        if r.status_code != 200:
            raise SourceUnavailable(f"nasa: HTTP {r.status_code}")
        items = (r.json().get("collection") or {}).get("items") or []
        if not items:
            raise SourceUnavailable(f"nasa: no results for '{shot}'")
        # Relevanz: das Hauptmotiv sollte im Titel stehen, sonst falsches Motiv
        # (z.B. "planet Venus" -> "Launch Vehicles"). Konkreter Planet hat Vorrang
        # (Subject-Lock gegen Saturn-Drift), sonst Eigenname, sonst laengstes Wort.
        planet = detect_planet(shot)
        if planet:
            subject = planet
        else:
            caps = re.findall(r"[A-Z][a-z]{2,}", shot)
            if caps:
                subject = max(caps, key=len).lower()
            else:
                words = [w for w in re.findall(r"[a-z]+", shot.lower()) if len(w) >= 4]
                subject = max(words, key=len) if words else ""

        def _title(it: dict) -> str:
            return str(((it.get("data") or [{}])[0]).get("title", "")).lower()

        # Nennt das Skript einen konkreten Planeten, dürfen Treffer mit einem
        # ANDEREN Planeten im Titel raus (Venus-Query liefert nie ein Saturn-Foto).
        wrong = {p for p in _PLANETS if p != planet} if planet else set()

        def _wrong_planet(it: dict) -> bool:
            t = _title(it)
            return any(re.search(rf"\b{p}\b", t) for p in wrong)

        photos = [it for it in items
                  if not _nasa_is_infographic(it) and not _wrong_planet(it)]
        on_subject = [it for it in photos if subject and subject in _title(it)]
        # Reihenfolge: Foto+Motiv-im-Titel -> Foto -> Rest. Bei Planet-Lock bleiben
        # Falsch-Planet-Treffer ganz draussen -> NASA scheitert lieber und faellt auf
        # flux (jetzt planet-gelockt) zurueck statt ein Saturn-Foto fuer Venus zu liefern.
        rest = [] if planet else [it for it in items if it not in photos]
        ordered = on_subject + [it for it in photos if it not in on_subject] + rest
        img = None
        for it in ordered[:12]:
            img = _nasa_download_jpg(it, out_dir)
            if img:
                break
        if not img:
            raise SourceUnavailable(f"nasa: no usable photo for '{shot}'")
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"nasa: {e}") from e
    return _ken_burns(img, out_dir, seconds)


# ---------- Wikimedia Commons (keyless, public-domain/CC) + Ken-Burns ----------
# Allzweck-Echtfoto-Quelle für nicht-Weltraum-Kanäle (Ozean-Kreaturen, Tiere,
# Arten, Natur) — das "NASA" für ocean/animal. Keyless API.
_WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
# Wie bei NASA: Schaubilder/Karten/Logos als B-Roll ungeeignet -> aussortieren.
_WIKI_SKIP = (
    "diagram", "map", "chart", "graph", "logo", "icon", "flag", "coat of arms",
    "svg", "drawing", "illustration", "schematic", "stamp", "seal of",
)


def _wikimedia(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    """Echtes Foto von Wikimedia Commons (gemeinfrei/CC). Sucht per Volltext,
    nimmt das erste echte JPG/PNG-Foto (keine Diagramme/SVGs), Ken-Burns."""
    params = {
        "action": "query", "generator": "search", "gsrsearch": f"{shot} filetype:bitmap",
        "gsrnamespace": "6", "gsrlimit": "15", "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata", "iiurlwidth": "1600", "format": "json",
    }
    try:
        r = httpx.get(_WIKIMEDIA_API, params=params,
                      headers={"User-Agent": "AutoShorts/1.0 (faceless-shorts; contact via repo)"},
                      timeout=30, follow_redirects=True)
        if r.status_code != 200:
            raise SourceUnavailable(f"wikimedia: HTTP {r.status_code}")
        pages = ((r.json().get("query") or {}).get("pages") or {})
        if not pages:
            raise SourceUnavailable(f"wikimedia: no results for '{shot}'")
        # Suchrang erhalten (index), echte Rasterfotos bevorzugen.
        cands = sorted(pages.values(), key=lambda p: p.get("index", 999))
        img = None
        for p in cands:
            ii = (p.get("imageinfo") or [{}])[0]
            mime = str(ii.get("mime", ""))
            title = str(p.get("title", "")).lower()
            if mime not in ("image/jpeg", "image/png"):
                continue
            if any(s in title for s in _WIKI_SKIP):
                continue
            # Lizenz pruefen: nur kommerziell-frei OHNE ShareAlike (PD/CC0/CC BY).
            # Alles andere (BY-SA/-NC/-ND/GFDL/fair-use/unbekannt) ueberspringen ->
            # kein Infringement auf monetarisierten Uploads.
            allowed, credit = _wiki_attribution(ii.get("extmetadata") or {})
            if not allowed:
                continue
            src = ii.get("thumburl") or ii.get("url")
            if not src:
                continue
            try:
                d = httpx.get(src, headers={"User-Agent": "AutoShorts/1.0"},
                              timeout=60, follow_redirects=True)
                if d.status_code == 200 and d.content:
                    ext = ".png" if mime == "image/png" else ".jpg"
                    fp = Path(out_dir) / f"wiki_{int(time.time()*1000)}{ext}"
                    fp.write_bytes(d.content)
                    img = str(fp)
                    if credit:                 # CC BY: Pflicht-Attribution sammeln
                        record_credit(out_dir, credit)
                    break
            except httpx.HTTPError:
                continue
        if not img:
            raise SourceUnavailable(f"wikimedia: no usable photo for '{shot}'")
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"wikimedia: {e}") from e
    return _ken_burns(img, out_dir, seconds)


# ---------- Free-license Stock-Video: Pixabay / Coverr (API-Key noetig) ----------
# Lizenz: Pixabay Content License + Coverr License = frei kommerziell, KEINE
# Attribution noetig (safe fuer monetisierbare Auto-Uploads). Beide liefern meist
# Landscape-mp4 -> auf 1080x1920 cover-cropen, damit compose einheitliche Clips hat.
def _to_portrait(src: str, out_dir: str, tag: str) -> str:
    """Beliebiges Video -> 1080x1920, 30fps, stumm (Cover-Crop). Vereinheitlicht
    Dimensionen fuer compose; entfernt Quellen-Audio (compose nutzt voice+bgm)."""
    out = Path(out_dir) / f"{tag}_{int(time.time()*1000)}.mp4"
    vf = ("scale=1080:1920:force_original_aspect_ratio=increase,"
          "crop=1080:1920,fps=30")
    p = subprocess.run(
        [get_ffmpeg(), "-y", "-i", src, "-vf", vf, "-an",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
        capture_output=True, text=True)
    if p.returncode != 0:
        raise SourceUnavailable(f"{tag}: ffmpeg portrait {p.stderr[-300:]}")
    return str(out)


def _download_mp4(url: str, out_dir: str, tag: str) -> str:
    """mp4 herunterladen, dann auf Portrait normalisieren. SourceUnavailable bei Fehler."""
    raw = Path(out_dir) / f"{tag}_src_{int(time.time()*1000)}.mp4"
    try:
        with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
            if r.status_code != 200:
                raise SourceUnavailable(f"{tag}: download HTTP {r.status_code}")
            with open(raw, "wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
    except httpx.HTTPError as e:
        raise SourceUnavailable(f"{tag}: download {e}") from e
    if not raw.exists() or raw.stat().st_size == 0:
        raise SourceUnavailable(f"{tag}: empty download")
    return _to_portrait(str(raw), out_dir, tag)


_PIXABAY_VIDEO = "https://pixabay.com/api/videos/"


def _pixabay_url(hits: list, seconds: int) -> str | None:
    """Brauchbare mp4-URL aus den Treffern: lang genug, portrait bevorzugt,
    beste verfuegbare Aufloesung (large->tiny)."""
    pool = [h for h in hits if float(h.get("duration", 0) or 0) >= seconds] or hits

    def is_portrait(h: dict) -> bool:
        v = (h.get("videos") or {}).get("large") or {}
        return v.get("height", 0) > v.get("width", 0)

    pool = [h for h in pool if is_portrait(h)] + [h for h in pool if not is_portrait(h)]
    for h in pool:
        vids = h.get("videos") or {}
        for size in ("large", "medium", "small", "tiny"):
            u = (vids.get(size) or {}).get("url")
            if u:
                return u
    return None


def _pixabay(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    key = cfg.load_settings().get("pixabay_api_key", "")
    if not key:
        raise SourceUnavailable("pixabay: api_key fehlt")
    try:
        r = httpx.get(_PIXABAY_VIDEO, params={"key": key, "q": shot, "per_page": 20,
                      "safesearch": "true"}, timeout=30, follow_redirects=True)
        if r.status_code != 200:
            raise SourceUnavailable(f"pixabay: HTTP {r.status_code}")
        hits = r.json().get("hits") or []
        if not hits:
            raise SourceUnavailable(f"pixabay: no results for '{shot}'")
        url = _pixabay_url(hits, seconds)
        if not url:
            raise SourceUnavailable("pixabay: no usable video url")
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"pixabay: {e}") from e
    return _download_mp4(url, out_dir, "pixabay")


_COVERR_VIDEO = "https://api.coverr.co/videos"


def _coverr(shot: str, out_dir: str, seconds: int, style: str = "") -> str:
    key = cfg.load_settings().get("coverr_api_key", "")
    if not key:
        raise SourceUnavailable("coverr: api_key fehlt")
    try:
        r = httpx.get(_COVERR_VIDEO, params={"query": shot, "page_size": 20,
                      "urls": "true", "api_key": key}, timeout=30, follow_redirects=True)
        if r.status_code != 200:
            raise SourceUnavailable(f"coverr: HTTP {r.status_code}")
        hits = r.json().get("hits") or []
        if not hits:
            raise SourceUnavailable(f"coverr: no results for '{shot}'")
        pool = [h for h in hits if float(h.get("duration", 0) or 0) >= seconds] or hits
        url = None
        for h in pool:
            urls = h.get("urls") or {}
            url = urls.get("mp4_download") or urls.get("mp4")
            if url:
                break
        if not url:
            raise SourceUnavailable("coverr: no usable video url")
    except SourceUnavailable:
        raise
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise SourceUnavailable(f"coverr: {e}") from e
    return _download_mp4(url, out_dir, "coverr")


# ---------- Content-aware Routing: Bild passend zum Text ----------
# Konkrete, real FOTOGRAFIERBARE Astro-Subjekte -> NASA-Echtmaterial.
_CONCRETE = (
    "sun", "solar", "mercury", "venus", "earth", "mars", "jupiter", "saturn",
    "uranus", "neptune", "pluto", "moon", "lunar", "comet", "asteroid",
    "meteor", "galaxy", "galaxies", "nebula", "star", "supernova",
    "milky way", "andromeda", "cluster", "deep field", "cosmic web",
    "hubble", "webb", "jwst", "apollo", "voyager", "telescope",
    "satellite", "eclipse", "aurora", "sunspot", "corona", "ring", "crater",
    "surface", "planet", "cosmos", "universe", "space station", "iss", "rover",
)
# Kosmische Objekte OHNE echtes Foto (NASA hat nur Diagramme/Illustrationen)
# -> generativ (flux) sieht dramatischer aus als ein beschriftetes Schaubild.
_NO_PHOTO = (
    "black hole", "neutron star", "event horizon", "accretion disk",
    "wormhole", "singularity", "dark matter", "dark energy", "big bang",
    "quasar", "pulsar", "magnetar", "white dwarf", "gamma ray burst",
)
# Abstrakte/hypothetische Begriffe -> NASA hat kein Foto -> generativ/Stock.
_ABSTRACT = (
    "imagine", "would", "could", "if you", "time slow", "slows down", "stretched",
    "spaghettif", "atoms", "future", "escape", "infinity", "infinite", "theory",
    "concept", "dream", "feel", "feeling", "terrifying", "dangerous", "freeze",
    "forever", "instant", "mind", "imagination", "energy", "fall in", "falling",
)


def is_no_photo(shot: str, text: str = "") -> bool:
    """True, wenn das Motiv nicht real fotografierbar ist (nur Diagramme bei NASA)
    -> sollte generativ erzeugt werden, nicht aus NASA."""
    blob = f"{shot} {text}".lower()
    return any(k in blob for k in _NO_PHOTO)


def route_priority(shot: str, text: str, base: list[str]) -> list[str]:
    """Quellen-Reihenfolge je Szene: echtes, fotografierbares Astro-Motiv ->
    NASA zuerst; abstrakt/hypothetisch ODER nicht-fotografierbar (black hole,
    neutron star ...) -> generativ/Stock zuerst, NASA ans Ende."""
    blob = f"{shot} {text}".lower()
    rest = [s for s in base if s != "nasa"]
    nasa_tail = rest + (["nasa"] if "nasa" in base else [])
    if is_no_photo(shot, text):
        return nasa_tail
    concrete = sum(1 for k in _CONCRETE if k in blob)
    abstract = sum(1 for k in _ABSTRACT if k in blob)
    if concrete > 0 and concrete >= abstract:
        return ["nasa"] + rest
    return nasa_tail


SOURCES = {
    "nasa": _nasa,
    "wikimedia": _wikimedia,
    "alibaba_image": _alibaba_image,
    "cloudflare": _cloudflare,
    "pollinations": _pollinations,
    "pexels": _pexels,
    "pixabay": _pixabay,
    "coverr": _coverr,
}

# Generative Bildquelle (flux) vs. Stock-Quellen (Keyword-Suche in echten Archiven).
# Wichtig fuer (a) Reihenfolge bei Action/abstrakten Szenen und (b) Query-Wahl:
# Stock will eine KURZE Keyword-Query, flux die volle Bildbeschreibung.
# cloudflare = beste Qualitaet (1080 nativ, aber Tageskontingent); pollinations =
# keyless, unbegrenzt, etwas weicher -> als Fallback, wenn cloudflare 429 wirft.
GENERATIVE_SOURCES = {"alibaba_image", "cloudflare", "pollinations"}


def prioritize(priority: list[str], prefer_generative: bool) -> list[str]:
    """Quellen nach Szenen-Typ ordnen. Generative Szene (Action/abstrakt/nicht
    fotografierbar) -> flux zuerst, Stock nur als Fallback; sonst Reihenfolge
    unveraendert. Verhindert, dass eine generative Szene auf einem generischen
    Stock-Clip landet, der breit matcht und flux nie erreicht."""
    if not prefer_generative:
        return priority
    gen = [s for s in priority if s in GENERATIVE_SOURCES]
    rest = [s for s in priority if s not in GENERATIVE_SOURCES]
    return gen + rest


def fetch_clip(shot: str, out_dir: str, seconds: int, priority: list[str],
               style: str = "", query: str | None = None) -> str:
    errors = []
    for name in priority:
        fn = SOURCES.get(name)
        if not fn:
            continue
        # Stock-Quellen brauchen kurze Keyword-Queries (lange Kino-Saetze finden
        # nichts -> generischer Fallback-Clip); flux will die volle Beschreibung.
        q = shot if name in GENERATIVE_SOURCES else (query or shot)
        try:
            return fn(q, out_dir, seconds, style)
        except SourceUnavailable as e:
            logger.warning(f"asset source {name} unavailable: {e}")
            errors.append(str(e))
    raise AllSourcesFailed("; ".join(errors))

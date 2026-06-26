"""Der eine Code-Ort pro Kanal: Manifest-Reader + Konventions-Asset-Resolver + sync.

resource/channels/<slug>/ enthält channel.toml (Definition) + Assets mit generischen
Namen. Assets werden per Konvention aufgelöst (kein Pfad im Config). Fail-soft:
fehlendes Manifest -> {}, fehlendes Asset -> None.
"""
import json
import tomllib
from pathlib import Path

from loguru import logger
from sqlmodel import select

from backend.settings import ROOT

CHANNELS_DIR = ROOT / "resource" / "channels"

# kind -> Dateiendung. outro ist ein Video, der Rest sind PNGs.
_EXT = {
    "watermark": "png", "outro": "mp4", "mark": "png", "plate": "png",
    "outro_cta": "png", "orb": "png", "scrim": "png",
    "youtube-avatar": "png", "youtube-banner": "png",
}


def slugs() -> list[str]:
    """Alle Kanal-Slugs (Unterordner unter channels/ mit channel.toml)."""
    if not CHANNELS_DIR.exists():
        return []
    return sorted(d.name for d in CHANNELS_DIR.iterdir()
                  if d.is_dir() and (d / "channel.toml").exists())


def channel_dir(slug: str) -> Path:
    return CHANNELS_DIR / slug


def manifest(slug: str) -> dict:
    """channel.toml -> dict. {} wenn nicht vorhanden/unlesbar (fail-soft)."""
    p = channel_dir(slug) / "channel.toml"
    if not p.exists():
        return {}
    try:
        with open(p, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        logger.warning(f"channel manifest unlesbar {slug}: {e}")
        return {}


def asset(slug: str, kind: str) -> str | None:
    """Pfad zu channels/<slug>/<kind>.<ext> per Konvention. None wenn fehlt."""
    ext = _EXT.get(kind)
    if not ext or not slug:
        return None
    p = channel_dir(slug) / f"{kind}.{ext}"
    return str(p) if p.exists() else None


# Manifest-Felder, die auf Channel-Skalar-Spalten gehen (nicht in den config-Blob).
_COLUMN_FIELDS = {"name", "niche", "voice_name", "slug"}

# Alt-Namen, die nicht dem "fourfifty <slug>"-Schema folgen -> expliziter Slug.
# (Der allererste Kanal hiess schlicht "fourfifty" = die universe-Nische.)
_NAME_SLUG_ALIASES = {"fourfifty": "universe"}


def _slug_for_name(name: str | None) -> str | None:
    """Aus einem Channel-Namen den vermutlichen Slug ableiten (Backfill-Heuristik).
    "fourfifty animal" -> "animal", "FourfiftyUniverse" -> "universe",
    Alt-Name "fourfifty" -> "universe". None wenn nichts ableitbar."""
    n = (name or "").strip().lower()
    if not n:
        return None
    if n in _NAME_SLUG_ALIASES:
        return _NAME_SLUG_ALIASES[n]
    rem = n.removeprefix("fourfifty").strip()
    return rem or None


def sync(slug: str) -> int:
    """Manifest -> DB. Mergt die Definition in config_json (live-only Felder bleiben),
    setzt slug/name/niche/voice_name. Upsert per slug, dann per name, dann Adoption
    eines sluglosen Alt-Kanals per Namens-Heuristik (verhindert Duplikate beim
    Rename/Backfill). Gibt Channel-id zurück."""
    from backend.db import get_session, init_db
    from backend.models import Channel

    m = manifest(slug)
    if not m:
        raise ValueError(f"kein Manifest für slug {slug!r}")

    # Nur nicht-Spalten-Felder gehen in den config-Blob
    blob = {k: v for k, v in m.items() if k not in _COLUMN_FIELDS}

    init_db()
    with get_session() as s:
        # Upsert: 1) per slug, 2) per exaktem name, 3) sluglosen Alt-Kanal adoptieren,
        # dessen Name auf diesen slug zeigt (z.B. DB "fourfifty" / "fourfifty animal"
        # vs. Manifest-Name "FourfiftyUniverse"). Erst danach neu anlegen.
        ch = s.exec(select(Channel).where(Channel.slug == slug)).first()
        if ch is None and m.get("name"):
            ch = s.exec(select(Channel).where(Channel.name == m["name"])).first()
        if ch is None:
            for cand in s.exec(select(Channel).where(
                    (Channel.slug == None) | (Channel.slug == ""))).all():  # noqa: E711
                if _slug_for_name(cand.name) == slug:
                    ch = cand
                    logger.info(f"sync: adoptiere sluglosen Kanal id={cand.id} "
                                f"name={cand.name!r} -> slug={slug!r}")
                    break
        if ch is None:
            ch = Channel(name=m.get("name", slug), slug=slug,
                         niche=m.get("niche", ""), config_json="{}")
            s.add(ch)

        # Skalar-Spalten setzen
        ch.slug = slug
        if m.get("name"):
            ch.name = m["name"]
        if m.get("niche"):
            ch.niche = m["niche"]
        if m.get("voice_name"):
            ch.voice_name = m["voice_name"]

        # Manifest in bestehenden config-Blob mergen (Manifest gewinnt; live-only Keys bleiben)
        existing = json.loads(ch.config_json or "{}")
        existing.update(blob)
        ch.config_json = json.dumps(existing, ensure_ascii=False)

        s.commit()
        s.refresh(ch)
        return ch.id


def sync_all() -> list[int]:
    """Alle bekannten Slugs synchen. Gibt Liste der Channel-ids zurück."""
    return [sync(slug) for slug in slugs()]

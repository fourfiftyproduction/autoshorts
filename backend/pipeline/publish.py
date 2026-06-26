import json

from loguru import logger

from backend import settings as cfg
from backend.models import Channel, State, VideoItem


def _channel_conf(item: VideoItem) -> dict:
    """Pro-Channel-Profil; fail-soft -> {} (kein DB/Channel -> globale Defaults)."""
    try:
        from backend.db import get_session
        with get_session() as s:
            ch = s.get(Channel, item.channel_id)
            return ch.config() if ch else {}
    except Exception as e:
        logger.warning(f"channel config lookup failed (using global defaults): {e}")
        return {}


def _yt(item: VideoItem, meta: dict) -> str:
    from backend.publishers.youtube import upload
    m = meta["youtube"]
    desc = m["caption"] + "\n" + " ".join(m["hashtags"])
    privacy = cfg.load_settings().get("publish_privacy", "private")
    conf = _channel_conf(item)
    return upload(item.video_path, m["title"], desc,
                  [h.lstrip("#") for h in m["hashtags"]], privacy_status=privacy,
                  token_path=conf.get("youtube_token_path") or None,
                  client_secret_path=conf.get("youtube_client_secret_path") or None)


def _tt(item: VideoItem, meta: dict) -> str:
    from backend.publishers.tiktok import upload
    m = meta["tiktok"]
    return upload(item.video_path, m["caption"] + " " + " ".join(m["hashtags"]))


def _ig(item: VideoItem, meta: dict) -> str:
    from backend.publishers.instagram import upload
    m = meta["instagram"]
    return upload(item.video_path, m["caption"] + "\n" + " ".join(m["hashtags"]))


_PLATFORMS = {"youtube": _yt, "tiktok": _tt, "instagram": _ig}


def _enabled() -> list:
    p = cfg.load_settings()["platforms"]
    return [k for k, v in p.items() if v]


def run(item: VideoItem) -> str:
    meta = json.loads(item.publish_meta_json or "{}")
    if not meta:
        from backend.pipeline.publishmeta import generate
        meta = generate(item.topic, item.script, channel_id=item.channel_id)
        item.publish_meta_json = json.dumps(meta)
    results = json.loads(item.published_json or "{}")
    for platform in _enabled():
        if str(results.get(platform, "")).startswith("http"):
            continue  # schon erfolgreich (Retry-Fall)
        fn = _PLATFORMS.get(platform)
        if fn is None:
            results[platform] = f"ERROR: unknown platform {platform}"
            continue
        try:
            results[platform] = fn(item, meta)
            logger.info(f"published {item.id} -> {platform}: {results[platform]}")
        except Exception as e:
            results[platform] = f"ERROR: {e}"
            logger.error(f"publish {platform} failed: {e}")
    item.published_json = json.dumps(results)
    enabled = _enabled()
    succeeded = [p for p in enabled if str(results.get(p, "")).startswith("http")]
    if enabled and not succeeded:
        # Kein einziger Upload erfolgreich -> Fehler werfen, damit der Worker das Item
        # nach FAILED routet statt es als "Fertig" zu maskieren (war bekannter Non-Blocker).
        # Teil-Erfolg (>=1 Plattform ok) bleibt bewusst published.
        errs = "; ".join(f"{p}: {results.get(p)}" for p in enabled)
        raise RuntimeError(f"all publishes failed: {errs}")
    return State.PUBLISHED

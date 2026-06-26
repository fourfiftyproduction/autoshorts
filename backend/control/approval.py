"""Freigabe-Logik (rein, testbar) — getrennt von der discord.py-I/O in bot.py.
approve_item lädt mit publishAt hoch (YouTube flippt selbst zum Zeitpunkt)."""
import json

from backend.control.slots import next_publish_at
from backend.models import State, VideoItem


def is_authorized(user_id: int, admin_id: int) -> bool:
    return user_id == admin_id


def approve_item(item: VideoItem, now, upload_fn, lead_minutes: int = 20,
                 meta_fn=None, slots=None, tz=None, scheduled=()) -> str:
    """Plant publishAt, lädt YouTube hoch (private+publishAt), setzt SCHEDULED.
    upload_fn(path, title, desc, tags, publish_at=...) -> url (injizierbar f. Tests).
    meta_fn(topic, script, music_credit) -> meta-dict, nur falls publish_meta_json leer.
    slots/tz/scheduled -> optionales Tages-Slot-Raster (siehe slots.next_publish_at);
    None = Phase-A-Verhalten (now + lead)."""
    meta = json.loads(item.publish_meta_json or "{}")
    if "youtube" not in meta:
        if meta_fn is None:
            from backend.pipeline.publishmeta import generate as meta_fn
        meta = meta_fn(item.topic, item.script, item.music_credit,
                       asset_credits=item.asset_credits)
        item.publish_meta_json = json.dumps(meta)
    m = meta["youtube"]
    desc = m["caption"] + "\n" + " ".join(m["hashtags"])
    publish_at = next_publish_at(now, lead_minutes, slots=slots, tz=tz,
                                 scheduled=scheduled)
    url = upload_fn(item.video_path, m["title"], desc,
                    [h.lstrip("#") for h in m["hashtags"]], publish_at=publish_at)
    item.publish_at = publish_at
    item.published_json = json.dumps({"youtube": url})
    item.state = State.SCHEDULED
    return url


def reject_item(item: VideoItem) -> VideoItem:
    item.state = State.REJECTED
    return item

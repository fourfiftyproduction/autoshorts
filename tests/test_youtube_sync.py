import json
from datetime import datetime, timezone

from backend.models import State, VideoItem
from backend.youtube_sync import apply_reconcile, extract_video_id, video_id_of

VID = "abcDEF123_-"  # 11 Zeichen, enthaelt URL-safe _ und -


def _item(**kw) -> VideoItem:
    it = VideoItem(channel_id=1)
    for k, v in kw.items():
        setattr(it, k, v)
    return it


def _pub(url: str) -> str:
    return json.dumps({"youtube": url})


def test_extract_video_id_forms():
    assert extract_video_id(f"https://youtube.com/shorts/{VID}") == VID
    assert extract_video_id(f"https://youtu.be/{VID}") == VID
    assert extract_video_id(f"https://www.youtube.com/watch?v={VID}") == VID
    assert extract_video_id(f"https://youtube.com/shorts/{VID}?feature=share") == VID
    assert extract_video_id(VID) == VID  # blanke ID
    assert extract_video_id("") is None
    assert extract_video_id("https://example.com/keine-id") is None


def test_video_id_of_reads_published_json():
    assert video_id_of(_item(published_json=_pub(f"https://youtube.com/shorts/{VID}"))) == VID
    assert video_id_of(_item(published_json="{}")) is None
    assert video_id_of(_item(published_json="kaputt")) is None
    # denormalisierte Spalte hat Vorrang
    assert video_id_of(_item(youtube_video_id=VID, published_json="{}")) == VID


def test_apply_reconcile_scheduled_to_published():
    it = _item(state=State.SCHEDULED, published_json=_pub(f"https://youtube.com/shorts/{VID}"))
    res = apply_reconcile([it], {VID: {"privacyStatus": "public"}})
    assert it.state == State.PUBLISHED
    assert it.youtube_state == "public"
    assert it.youtube_video_id == VID
    assert res == {"checked": 1, "published": 1, "deleted": 0}


def test_apply_reconcile_missing_video_marks_deleted_and_expired():
    it = _item(state=State.PUBLISHED, published_json=_pub(f"https://youtube.com/shorts/{VID}"))
    res = apply_reconcile([it], {})  # nicht in der YT-Antwort -> geloescht
    assert it.youtube_state == "deleted"
    assert it.state == State.EXPIRED
    assert res["deleted"] == 1
    # idempotent: zweiter Lauf zaehlt nicht erneut
    res2 = apply_reconcile([it], {})
    assert res2["deleted"] == 0


def test_apply_reconcile_scheduled_private_stays_and_updates_publish_at():
    it = _item(state=State.SCHEDULED, published_json=_pub(f"https://youtube.com/shorts/{VID}"))
    res = apply_reconcile([it], {VID: {"privacyStatus": "private", "publishAt": "2026-07-01T16:00:00Z"}})
    assert it.state == State.SCHEDULED
    assert it.youtube_state == "private"
    assert it.publish_at == datetime(2026, 7, 1, 16, 0, tzinfo=timezone.utc)
    assert res["published"] == 0


def test_apply_reconcile_ignores_items_without_video_id():
    it = _item(state=State.IDEA)
    res = apply_reconcile([it], {})
    assert res["checked"] == 0
    assert it.state == State.IDEA

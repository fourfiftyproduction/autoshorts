import json
from datetime import datetime, timedelta, timezone

from backend.control import approval
from backend.models import State, VideoItem


def _item(meta=True):
    pm = json.dumps({"youtube": {"title": "t", "caption": "c",
                                 "hashtags": ["#a", "#b"]}}) if meta else "{}"
    return VideoItem(channel_id=1, topic="Saturn floats", script="...",
                     video_path="storage/9/final.mp4",
                     state=State.AWAITING_APPROVAL, publish_meta_json=pm)


def test_is_authorized():
    assert approval.is_authorized(42, 42)
    assert not approval.is_authorized(7, 42)


def test_approve_schedules_with_publish_at():
    captured = {}

    def fake_upload(path, title, desc, tags, publish_at=None):
        captured.update(path=path, title=title, desc=desc, tags=tags, publish_at=publish_at)
        return "https://youtube.com/shorts/X"

    now = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
    item = _item()
    url = approval.approve_item(item, now=now, upload_fn=fake_upload, lead_minutes=20)

    assert url == "https://youtube.com/shorts/X"
    assert item.state == State.SCHEDULED
    assert item.publish_at == now + timedelta(minutes=20)
    assert captured["publish_at"] == item.publish_at
    assert captured["tags"] == ["a", "b"]                # '#' gestrippt
    assert captured["desc"].startswith("c")
    assert json.loads(item.published_json)["youtube"] == url


def test_approve_generates_meta_when_missing():
    item = _item(meta=False)
    called = {}

    def fake_meta(topic, script, music_credit="", asset_credits=""):
        called["topic"] = topic
        return {"youtube": {"title": "gen", "caption": "gc", "hashtags": ["#z"]}}

    def fake_upload(path, title, desc, tags, publish_at=None):
        called["title"] = title
        return "https://youtube.com/shorts/Y"

    approval.approve_item(item, now=datetime(2026, 6, 15, tzinfo=timezone.utc),
                          upload_fn=fake_upload, meta_fn=fake_meta)
    assert called["topic"] == "Saturn floats"
    assert called["title"] == "gen"
    assert json.loads(item.publish_meta_json)["youtube"]["title"] == "gen"


def test_reject_sets_state():
    item = _item()
    approval.reject_item(item)
    assert item.state == State.REJECTED

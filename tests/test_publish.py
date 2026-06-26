import json

from backend.models import State, VideoItem
from backend.pipeline import publish


def _item():
    return VideoItem(channel_id=1, topic="T", video_path="v.mp4",
                     publish_meta_json=json.dumps({
                         "youtube": {"title": "t", "caption": "c", "hashtags": ["#a"]},
                         "tiktok": {"title": "", "caption": "c", "hashtags": ["#a"]},
                         "instagram": {"title": "", "caption": "c", "hashtags": ["#a"]}}))


def test_yt_passes_privacy_from_settings(monkeypatch):
    captured = {}
    import backend.publishers.youtube as yt
    monkeypatch.setattr(yt, "upload",
                        lambda *a, privacy_status="public", **k: captured.setdefault("p", privacy_status) or "https://yt/x")
    monkeypatch.setattr(publish.cfg, "load_settings",
                        lambda: {"publish_privacy": "unlisted"})
    publish._yt(_item(), json.loads(_item().publish_meta_json))
    assert captured["p"] == "unlisted"


def test_publish_all_ok(monkeypatch):
    monkeypatch.setattr(publish, "_PLATFORMS", {
        "youtube": lambda item, meta: "https://yt/x",
        "tiktok": lambda item, meta: "https://tt/x",
    })
    monkeypatch.setattr(publish, "_enabled", lambda: ["youtube", "tiktok"])
    item = _item()
    assert publish.run(item) == State.PUBLISHED
    assert json.loads(item.published_json)["youtube"] == "https://yt/x"


def test_partial_failure_still_publishes_rest(monkeypatch):
    def boom(item, meta): raise RuntimeError("selector broke")
    monkeypatch.setattr(publish, "_PLATFORMS", {
        "youtube": lambda item, meta: "https://yt/x", "tiktok": boom})
    monkeypatch.setattr(publish, "_enabled", lambda: ["youtube", "tiktok"])
    item = _item()
    assert publish.run(item) == State.PUBLISHED
    result = json.loads(item.published_json)
    assert result["youtube"].startswith("https://")
    assert result["tiktok"].startswith("ERROR:")


def test_retry_skips_already_published(monkeypatch):
    calls = []
    def yt(item, meta): calls.append("yt"); return "https://yt/x"
    monkeypatch.setattr(publish, "_PLATFORMS", {"youtube": yt})
    monkeypatch.setattr(publish, "_enabled", lambda: ["youtube"])
    item = _item()
    item.published_json = json.dumps({"youtube": "https://yt/already"})
    publish.run(item)
    assert calls == []
    assert json.loads(item.published_json)["youtube"] == "https://yt/already"

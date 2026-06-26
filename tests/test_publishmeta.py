import json

from backend.pipeline import publishmeta


FAKE = json.dumps({
    "youtube": {"title": "T", "caption": "d", "hashtags": ["#shorts", "#ai"]},
    "tiktok": {"title": "", "caption": "c #ai", "hashtags": ["#ai", "#fyp"]},
    "instagram": {"title": "", "caption": "c", "hashtags": ["#reels"]},
})


def test_generate_meta(monkeypatch):
    monkeypatch.setattr(publishmeta, "_llm", lambda p: FAKE)
    meta = publishmeta.generate("topic", "script text")
    assert meta["youtube"]["title"] == "T"
    assert "#fyp" in meta["tiktok"]["hashtags"]


def test_generate_appends_music_credit(monkeypatch):
    from backend.pipeline import publishmeta
    monkeypatch.setattr(publishmeta, "_llm", lambda p: (
        '{"youtube":{"title":"T","caption":"yt cap","hashtags":["#a"]},'
        '"tiktok":{"title":"","caption":"tt cap","hashtags":["#fyp"]},'
        '"instagram":{"title":"","caption":"ig cap","hashtags":["#reels"]}}'))
    monkeypatch.setattr(publishmeta.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(publishmeta.brand, "load", lambda *a, **k: {"niche": ""})
    meta = publishmeta.generate("topic", "script", music_credit="Cosmic Drift|Nova")
    line = 'Music: "Cosmic Drift" by Nova (CC BY) — via Jamendo'
    assert line in meta["youtube"]["caption"]
    assert line in meta["instagram"]["caption"]
    assert line not in meta["tiktok"]["caption"]   # 150-Zeichen-Limit -> kein Anhang


def test_generate_no_credit_no_line(monkeypatch):
    from backend.pipeline import publishmeta
    monkeypatch.setattr(publishmeta, "_llm", lambda p: (
        '{"youtube":{"title":"T","caption":"yt","hashtags":[]},'
        '"tiktok":{"title":"","caption":"tt","hashtags":[]},'
        '"instagram":{"title":"","caption":"ig","hashtags":[]}}'))
    monkeypatch.setattr(publishmeta.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(publishmeta.brand, "load", lambda *a, **k: {"niche": ""})
    meta = publishmeta.generate("t", "s")
    assert "Music:" not in meta["youtube"]["caption"]

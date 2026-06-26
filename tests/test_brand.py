import json

from backend.pipeline import brand, ideas, publishmeta, research, script


def test_prompt_block_empty_when_no_profile(monkeypatch):
    monkeypatch.setattr(brand.cfg, "load_settings", lambda: {"brand": {}})
    assert brand.prompt_block() == ""


def test_prompt_block_includes_fields(monkeypatch):
    monkeypatch.setattr(brand.cfg, "load_settings", lambda: {"brand": {
        "name": "The Abstract", "handle": "@theabstract", "tagline": "Research, explained.",
        "niche": "new research", "audience": "curious pros", "persona": "calm guide"}})
    b = brand.prompt_block()
    assert "The Abstract (@theabstract)" in b and "Research, explained." in b
    assert "new research" in b and "curious pros" in b and "calm guide" in b


def test_ideas_prompt_carries_brand(monkeypatch):
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    def fake_llm(p):
        seen["p"] = p
        return "[]"
    monkeypatch.setattr(ideas, "_llm", fake_llm)
    monkeypatch.setattr(brand.cfg, "load_settings",
                        lambda: {"brand": {"name": "The Abstract", "persona": "calm guide"}})
    ideas.generate("science", count=2)
    assert "The Abstract" in seen["p"] and "calm guide" in seen["p"]


def test_script_prompt_carries_brand(monkeypatch):
    seen = {}
    def fake_llm(p):
        seen["p"] = p
        return json.dumps({"script": "x", "scenes": []})
    monkeypatch.setattr(script, "_llm", fake_llm)
    monkeypatch.setattr(script.cfg, "load_settings",
                        lambda: {"script_freshness": "off", "brand": {"persona": "calm guide"}})
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "")

    from backend.models import VideoItem
    script.run(VideoItem(topic="t", hook_format="curiosity_gap"))
    assert "calm guide" in seen["p"]


def test_publishmeta_prompt_carries_brand(monkeypatch):
    seen = {}
    monkeypatch.setattr(publishmeta, "_llm",
                        lambda p: seen.setdefault("p", p) or '{"youtube":{"title":"t","caption":"c","hashtags":[]}}')
    monkeypatch.setattr(brand.cfg, "load_settings",
                        lambda: {"brand": {"name": "The Abstract", "handle": "@theabstract"}})
    publishmeta.generate("topic", "script body")
    assert "@theabstract" in seen["p"]

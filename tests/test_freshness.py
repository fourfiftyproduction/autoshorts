import json

import pytest

from backend.pipeline import freshness, script


def test_off_returns_empty():
    assert freshness.context("anything", "off") == ""


def test_rss_block_uses_headlines(monkeypatch):
    monkeypatch.setattr(freshness, "_fetch_trends", lambda t, limit=6: ["A wins", "B leaks"])
    out = freshness.context("topic", "rss")
    assert "A wins" in out and "B leaks" in out and out.startswith("Today is")


def test_rss_block_empty_on_failure(monkeypatch):
    def boom(t, limit=6): raise RuntimeError("net")
    monkeypatch.setattr(freshness, "_fetch_trends", boom)
    assert freshness.context("topic", "rss") == ""


def test_search_without_key_returns_empty(monkeypatch):
    monkeypatch.setattr(freshness.cfg, "load_settings", lambda: {"tavily_api_key": ""})
    assert freshness.search_block("topic") == ""


def test_search_falls_back_to_rss(monkeypatch):
    # search leer + articles leer -> rss (unterste Stufe der Cascade)
    monkeypatch.setattr(freshness, "search_block", lambda t: "")
    monkeypatch.setattr(freshness, "articles_block", lambda t, **k: "")
    monkeypatch.setattr(freshness, "_fetch_trends", lambda t, limit=6: ["headline X"])
    out = freshness.context("topic", "search")
    assert "headline X" in out


def test_search_cascade_prefers_articles_over_rss(monkeypatch):
    # search leer, articles liefert -> rss wird NICHT mehr gebraucht
    monkeypatch.setattr(freshness, "search_block", lambda t: "")
    monkeypatch.setattr(freshness, "articles_block", lambda t, **k: "ARTICLE-FACTS")
    monkeypatch.setattr(freshness, "_fetch_trends",
                        lambda t, limit=6: (_ for _ in ()).throw(AssertionError("rss darf nicht laufen")))
    assert freshness.context("topic", "search") == "ARTICLE-FACTS"


def test_search_cascade_prefers_search(monkeypatch):
    monkeypatch.setattr(freshness, "search_block", lambda t: "GROUNDED")
    monkeypatch.setattr(freshness, "articles_block",
                        lambda t, **k: (_ for _ in ()).throw(AssertionError("articles darf nicht laufen")))
    assert freshness.context("topic", "search") == "GROUNDED"


def test_auto_without_paidkey_uses_articles(monkeypatch):
    # auto = search(kein Key -> "") -> articles -> rss
    monkeypatch.setattr(freshness.cfg, "load_settings", lambda: {"tavily_api_key": ""})
    monkeypatch.setattr(freshness, "articles_block", lambda t, **k: "ARTICLE-FACTS")
    assert freshness.context("topic", "auto") == "ARTICLE-FACTS"


def test_cascade_is_fail_soft(monkeypatch):
    # eine Quelle wirft -> Cascade faengt ab und geht weiter (nie Skript-Bruch)
    monkeypatch.setattr(freshness, "search_block",
                        lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(freshness, "articles_block", lambda t, **k: "")
    monkeypatch.setattr(freshness, "_fetch_trends", lambda t, limit=6: ["headline Y"])
    out = freshness.context("topic", "auto")
    assert "headline Y" in out


def test_script_run_injects_freshness(monkeypatch):
    captured = {}
    def fake_llm(prompt):
        captured["prompt"] = prompt
        return json.dumps({"script": "hi", "scenes": [{"text": "a", "shot": "b", "source": "stock"}]})
    monkeypatch.setattr(script, "_llm", fake_llm)
    monkeypatch.setattr(script.cfg, "load_settings", lambda: {"script_freshness": "rss"})
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "FRESH-CONTEXT-BLOCK")

    from backend.models import VideoItem
    item = VideoItem(topic="quantum", hook_format="curiosity_gap")
    script.run(item)
    assert "FRESH-CONTEXT-BLOCK" in captured["prompt"]
    assert item.script == "hi"


def test_script_run_no_freshness_when_empty(monkeypatch):
    captured = {}
    def fake_llm(prompt):
        captured["prompt"] = prompt
        return json.dumps({"script": "hi", "scenes": []})
    monkeypatch.setattr(script, "_llm", fake_llm)
    monkeypatch.setattr(script.cfg, "load_settings", lambda: {"script_freshness": "off"})
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "")

    from backend.models import VideoItem
    item = VideoItem(topic="quantum", hook_format="curiosity_gap")
    script.run(item)
    # leerer Block -> kein doppelter Leerraum-Marker, Prompt bleibt valide
    assert "Topic: quantum" in captured["prompt"]

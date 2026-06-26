import json

import pytest
from fastapi.testclient import TestClient

from backend import db, main
from backend.pipeline import ideas, research


FAKE_IDEAS_JSON = json.dumps([
    {"topic": "AI replaces pilots", "hook_format": "pattern_interrupt"},
    {"topic": "Saturn rings on Earth", "hook_format": "curiosity_gap"},
])


def test_generate_ideas_parses_lines(monkeypatch):
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(ideas, "_llm", lambda p: FAKE_IDEAS_JSON)
    out = ideas.generate("AI/Tech", count=2)
    assert len(out) == 2 and out[0]["hook_format"] == "pattern_interrupt"


def test_headlines_feed_into_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends",
                        lambda niche, limit=15: ["Nvidia ships new chip", "EU passes AI law"])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    def fake_llm(p):
        seen["prompt"] = p
        return FAKE_IDEAS_JSON
    monkeypatch.setattr(ideas, "_llm", fake_llm)
    ideas.generate("AI/Tech", count=2)
    assert "Nvidia ships new chip" in seen["prompt"]
    assert "EU passes AI law" in seen["prompt"]


def test_avoid_topics_feed_into_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    def fake_llm(p):
        seen["prompt"] = p
        return FAKE_IDEAS_JSON
    monkeypatch.setattr(ideas, "_llm", fake_llm)
    ideas.generate("space", count=2, avoid=["Why Venus is hottest", "Black hole spaghettification"])
    assert "do NOT repeat these topics" in seen["prompt"]
    assert "Why Venus is hottest" in seen["prompt"]


def test_no_avoid_block_when_empty(monkeypatch):
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    monkeypatch.setattr(ideas, "_llm", lambda p: seen.setdefault("prompt", p) or FAKE_IDEAS_JSON)
    ideas.generate("space", count=2)
    assert "do NOT repeat these topics" not in seen["prompt"]


def test_create_ideas_passes_recent_topics_as_avoid(tmp_path, monkeypatch):
    from backend import db, generation
    from backend.models import Channel, VideoItem
    db.init_db(tmp_path / "dedup.db")
    with db.get_session() as s:
        ch = Channel(name="space_chan", niche="space")
        s.add(ch); s.commit(); s.refresh(ch)
        for t in ("Old topic A", "Old topic B"):
            s.add(VideoItem(channel_id=ch.id, topic=t))
        s.commit()
        cid = ch.id
    seen = {}
    def fake_generate(niche, count, brand_block=None, avoid=None, paper_feeds=None, news_feeds=None):
        seen["avoid"] = avoid
        return [{"topic": "Fresh idea", "hook_format": "curiosity_gap"}]
    monkeypatch.setattr("backend.pipeline.ideas.generate", fake_generate)
    monkeypatch.setattr("backend.pipeline.virality.score", lambda lst, niche="": lst)
    generation.create_ideas(cid, 1)
    assert set(seen["avoid"]) == {"Old topic A", "Old topic B"}


_ARXIV_ATOM = """<feed>
  <title>arxiv feed title (should be ignored)</title>
  <entry><title>Evidence of   water plumes on   Europa</title><author>x</author></entry>
  <entry><title>A new measurement of the Hubble constant</title></entry>
</feed>"""


def test_fetch_arxiv_parses_entry_titles(monkeypatch):
    class R:
        status_code = 200
        text = _ARXIV_ATOM
        def raise_for_status(self): pass
    monkeypatch.setattr(ideas.httpx, "get", lambda *a, **k: R())
    out = ideas._fetch_arxiv("astro-ph")
    assert out == ["Evidence of water plumes on Europa",
                   "A new measurement of the Hubble constant"]
    assert "arxiv feed title" not in " ".join(out)   # Feed-Titel raus


def test_fetch_arxiv_field_category_vs_search(monkeypatch):
    seen = {}
    class R:
        status_code = 200
        text = "<feed></feed>"
        def raise_for_status(self): pass
    def fake_get(url, params=None, **k):
        seen["q"] = params["search_query"]
        return R()
    monkeypatch.setattr(ideas.httpx, "get", fake_get)
    ideas._fetch_arxiv("astro-ph")
    assert seen["q"] == "cat:astro-ph"
    ideas._fetch_arxiv("dark matter halos")   # freier Begriff -> all:
    assert seen["q"] == "all:dark matter halos"


def test_paper_feeds_inject_into_prompt(monkeypatch):
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    monkeypatch.setattr(ideas, "_fetch_arxiv", lambda feed, limit=8: ["Quantum foam at the Planck scale"])
    monkeypatch.setattr(ideas, "_llm", lambda p: seen.setdefault("prompt", p) or FAKE_IDEAS_JSON)
    ideas.generate("space", count=2, paper_feeds=["astro-ph"])
    assert "Recent research papers" in seen["prompt"]
    assert "Quantum foam at the Planck scale" in seen["prompt"]


def test_arxiv_failure_does_not_break_generation(monkeypatch):
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: ["news Z"])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")
    def boom(feed, limit=8): raise RuntimeError("arxiv down")
    monkeypatch.setattr(ideas, "_fetch_arxiv", boom)
    monkeypatch.setattr(ideas, "_llm", lambda p: FAKE_IDEAS_JSON)
    out = ideas.generate("space", count=2, paper_feeds=["astro-ph"])
    assert len(out) == 2   # laeuft trotz arxiv-Ausfall weiter


_ARXIV_ATOM_IDS = """<feed>
  <title>arxiv feed title</title>
  <entry><id>http://arxiv.org/abs/2401.00001</id><title>Water plumes on Europa</title></entry>
  <entry><id>http://arxiv.org/abs/2401.00002</id><title>New Hubble constant</title></entry>
</feed>"""


def test_fetch_arxiv_entries_parse_title_and_url(monkeypatch):
    class R:
        status_code = 200
        text = _ARXIV_ATOM_IDS
        def raise_for_status(self): pass
    monkeypatch.setattr(ideas.httpx, "get", lambda *a, **k: R())
    ents = ideas._fetch_arxiv_entries("astro-ph")
    assert ents[0] == {"title": "Water plumes on Europa", "url": "http://arxiv.org/abs/2401.00001"}
    assert ents[1]["url"].endswith("2401.00002")


def test_create_ideas_mixes_paper_ingest(tmp_path, monkeypatch):
    from backend import db, generation
    from backend.models import Channel, VideoItem
    db.init_db(tmp_path / "mix.db")
    with db.get_session() as s:
        ch = Channel(name="space_chan", niche="space",
                     config_json='{"paper_feeds":["astro-ph"],"paper_ingest_count":1}')
        s.add(ch); s.commit(); s.refresh(ch); cid = ch.id
    captured = {}
    def fake_generate(niche, count, brand_block=None, avoid=None, paper_feeds=None, news_feeds=None):
        captured["news_n"] = count
        return [{"topic": "News topic", "hook_format": "curiosity_gap"}]
    monkeypatch.setattr("backend.pipeline.ideas.generate", fake_generate)
    monkeypatch.setattr("backend.pipeline.ideas._fetch_arxiv_entries",
                        lambda feed, limit=8: [{"title": "Paper", "url": "http://arxiv.org/abs/1"}])
    monkeypatch.setattr("backend.pipeline.ingest.from_source",
                        lambda url: {"topic": "Paper-derived topic", "hook_format": "pattern_interrupt"})
    monkeypatch.setattr("backend.pipeline.virality.score", lambda lst, niche="": lst)
    generation.create_ideas(cid, 3)
    assert captured["news_n"] == 2          # 3 - 1 Paper
    with db.get_session() as s:
        topics = {i.topic for i in s.exec(__import__("sqlmodel").select(VideoItem)).all()}
    assert {"News topic", "Paper-derived topic"} <= topics


def test_paper_ingest_failsoft_keeps_news(tmp_path, monkeypatch):
    from backend import db, generation
    from backend.models import Channel, VideoItem
    db.init_db(tmp_path / "failsoft.db")
    with db.get_session() as s:
        ch = Channel(name="c", niche="space",
                     config_json='{"paper_feeds":["astro-ph"],"paper_ingest_count":1}')
        s.add(ch); s.commit(); s.refresh(ch); cid = ch.id
    monkeypatch.setattr("backend.pipeline.ideas.generate",
                        lambda *a, **k: [{"topic": "News only", "hook_format": "curiosity_gap"}])
    monkeypatch.setattr("backend.pipeline.ideas._fetch_arxiv_entries",
                        lambda feed, limit=8: [{"title": "P", "url": "http://arxiv.org/abs/1"}])
    def boom(url): raise RuntimeError("ingest down")
    monkeypatch.setattr("backend.pipeline.ingest.from_source", boom)
    monkeypatch.setattr("backend.pipeline.virality.score", lambda lst, niche="": lst)
    ids = generation.create_ideas(cid, 3)
    assert len(ids) == 1   # Paper-Ingest scheitert -> nur News, kein Crash


def test_trend_fetch_failure_falls_back(monkeypatch):
    def boom(niche, limit=15):
        raise RuntimeError("news down")
    monkeypatch.setattr(ideas, "_fetch_trends", boom)
    monkeypatch.setattr(ideas, "_llm", lambda p: FAKE_IDEAS_JSON)
    out = ideas.generate("AI/Tech", count=2)
    assert len(out) == 2  # Generierung laeuft trotz Trend-Ausfall weiter


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOSHORTS_NO_WORKER", "1")
    monkeypatch.setattr(main.cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main.cfg, "SETTINGS_FILE", tmp_path / "settings.json")
    db.init_db(tmp_path / "ideas.db")
    return TestClient(main.app)


FAKE_SCORES_JSON = json.dumps([
    {"index": 0, "score": 90, "reason": "strong hook"},
    {"index": 1, "score": 80, "reason": "curious"},
])


def test_generate_ideas_endpoint_creates_items(client, monkeypatch):
    monkeypatch.setattr("backend.pipeline.ideas._fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr("backend.pipeline.ideas._llm", lambda p: FAKE_IDEAS_JSON)
    monkeypatch.setattr("backend.pipeline.virality._llm", lambda p: FAKE_SCORES_JSON)
    ch = client.post("/api/channels", json={"name": "tech_chan", "niche": "AI/Tech"}).json()
    r = client.post(f"/api/channels/{ch['id']}/generate_ideas", params={"count": 2})
    assert r.status_code == 200
    items = r.json()
    assert len(items) == 2
    # absteigend nach virality_score sortiert
    assert items[0]["topic"] == "AI replaces pilots" and items[0]["virality_score"] == 90
    assert items[1]["hook_format"] == "curiosity_gap" and items[1]["virality_score"] == 80


def test_generate_ideas_endpoint_404_for_unknown_channel(client):
    r = client.post("/api/channels/9999/generate_ideas")
    assert r.status_code == 404

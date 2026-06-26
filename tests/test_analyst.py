"""Tests fuer die aeussere Schleife (Analyst: Analytics -> STATE)."""
from backend import db as dbmod
from backend.db import get_session
from backend.loop import analyst, state
from backend.models import Channel, VideoItem, VideoStat


def _seed(tmp_path, n=10, with_analytics=True):
    dbmod.init_db(tmp_path / "a.db")
    with get_session() as s:
        ch = Channel(name="T", niche="space")
        s.add(ch); s.commit(); s.refresh(ch)
        cid = ch.id
        for i in range(n):
            it = VideoItem(channel_id=cid, topic=f"topic {i}", hook_format="curiosity_gap")
            s.add(it); s.commit(); s.refresh(it)
            vs = VideoStat(video_id=it.id, views=1000 + i,
                           avg_view_pct=(60.0 if with_analytics else None), ctr=5.5)
            s.add(vs); s.commit()
    return cid


def test_skips_when_too_few_videos(monkeypatch, tmp_path):
    cid = _seed(tmp_path, n=3)
    monkeypatch.setattr(analyst, "_llm",
                        lambda p: (_ for _ in ()).throw(AssertionError("LLM must not be called")))
    assert analyst.analyze_channel(cid, min_videos=8) == {}


def test_skips_videos_without_analytics(monkeypatch, tmp_path):
    cid = _seed(tmp_path, n=12, with_analytics=False)   # avg_view_pct None -> nicht ausgewertet
    monkeypatch.setattr(analyst, "_llm",
                        lambda p: (_ for _ in ()).throw(AssertionError("LLM must not be called")))
    assert analyst.analyze_channel(cid, min_videos=8) == {}


def test_writes_lessons_to_state(monkeypatch, tmp_path):
    cid = _seed(tmp_path, n=10)
    monkeypatch.setattr(analyst, "_llm", lambda p: (
        '{"winning_hooks":["curiosity gap on scale"],"winning_topics":["cosmic distance"],'
        '"title_patterns":["lead with a number"],"avoid":["dry definitions"],'
        '"notes":"open mid-tension, answer the why"}'))
    out = analyst.analyze_channel(cid, min_videos=8)
    assert out["winning_hooks"] == ["curiosity gap on scale"]
    assert out["n_videos"] == 10
    saved = state.get_lessons(cid)
    assert saved["avoid"] == ["dry definitions"]


def test_failsoft_on_bad_llm(monkeypatch, tmp_path):
    cid = _seed(tmp_path, n=10)
    monkeypatch.setattr(analyst, "_llm", lambda p: "not json")
    assert analyst.analyze_channel(cid, min_videos=8) == {}
    assert state.get_lessons(cid) == {}      # STATE bleibt leer


def test_rows_include_metrics(monkeypatch, tmp_path):
    cid = _seed(tmp_path, n=9)
    captured = {}
    monkeypatch.setattr(analyst, "_llm", lambda p: (captured.setdefault("p", p),
        '{"winning_hooks":[],"winning_topics":[],"title_patterns":[],"avoid":[],"notes":"x"}')[1])
    analyst.analyze_channel(cid, min_videos=8)
    assert "curiosity_gap" in captured["p"] and "topic 0" in captured["p"]

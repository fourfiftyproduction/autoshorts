"""Tests fuer die Ideen-Auswahl-Schleife (overgenerate + die staerksten behalten)."""
import backend.settings as cfg
from backend import db as dbmod, generation
from backend.db import get_session
from backend.models import Channel, VideoItem
from backend.pipeline import brand, ideas, virality


def _make_channel(tmp_path):
    dbmod.init_db(tmp_path / "g.db")
    with get_session() as s:
        ch = Channel(name="T", niche="space")
        s.add(ch); s.commit(); s.refresh(ch)
        return ch.id


def _patch_gen(monkeypatch, settings):
    monkeypatch.setattr(cfg, "load_settings", lambda: settings)
    monkeypatch.setattr(brand, "prompt_block", lambda cid: "")

    def fake_gen(niche, n, **kw):
        return [{"topic": f"t{i}", "hook_format": "curiosity_gap"} for i in range(n)]
    monkeypatch.setattr(ideas, "generate", fake_gen)

    def fake_score(lst, niche=""):
        for i, it in enumerate(lst):
            it["virality_score"] = max(0, 95 - i * 10)
            it["virality_reason"] = "r"
        return sorted(lst, key=lambda d: d["virality_score"], reverse=True)
    monkeypatch.setattr(virality, "score", fake_score)
    return fake_gen


def test_select_overgenerates_and_keeps_top_count(monkeypatch, tmp_path):
    cid = _make_channel(tmp_path)
    seen = {}
    base = {**cfg.DEFAULT_SETTINGS, "loop_idea_select": True,
            "idea_overgenerate_factor": 3.0, "idea_quality_bar": 50}
    _patch_gen(monkeypatch, base)

    real_gen = ideas.generate
    def spy(niche, n, **kw):
        seen["n"] = n
        return real_gen(niche, n, **kw)
    monkeypatch.setattr(ideas, "generate", spy)

    ids = generation.create_ideas(cid, count=2)
    assert seen["n"] == 6                     # 2 * factor 3 ueber-generiert
    assert len(ids) == 2                      # nur die staerksten 2 behalten
    with get_session() as s:
        topics = {s.get(VideoItem, i).topic for i in ids}
    assert topics == {"t0", "t1"}             # hoechste Scores


def test_select_off_is_unchanged(monkeypatch, tmp_path):
    cid = _make_channel(tmp_path)
    seen = {}
    base = {**cfg.DEFAULT_SETTINGS, "loop_idea_select": False}
    _patch_gen(monkeypatch, base)
    real_gen = ideas.generate
    def spy(niche, n, **kw):
        seen["n"] = n
        return real_gen(niche, n, **kw)
    monkeypatch.setattr(ideas, "generate", spy)

    ids = generation.create_ideas(cid, count=3)
    assert seen["n"] == 3                      # kein Overgenerate
    assert len(ids) == 3


def test_select_never_underproduces_below_bar(monkeypatch, tmp_path):
    """Wenn zu wenige die Latte schaffen, trotzdem bis count auffuellen."""
    cid = _make_channel(tmp_path)
    base = {**cfg.DEFAULT_SETTINGS, "loop_idea_select": True,
            "idea_overgenerate_factor": 2.0, "idea_quality_bar": 999}  # niemand schafft die Latte
    _patch_gen(monkeypatch, base)
    ids = generation.create_ideas(cid, count=2)
    assert len(ids) == 2                       # Produktion stockt nicht

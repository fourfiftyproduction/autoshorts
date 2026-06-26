"""Multi-Channel: Channel.config()-Merge, channel-aware brand, scheduler._due_channels."""
import json

from backend import settings as cfg
from backend.db import get_session, init_db
from backend.models import Channel


GLOBAL = {
    "brand": {"name": "fourfifty universe", "handle": "@fourfiftyuniverse",
              "niche": "cosmos", "persona": "calm awe guide", "caption_highlight": "#8533B7"},
    "asset_priority": ["nasa", "cloudflare", "pexels"],
}


def test_config_empty_blob_falls_back_to_global(monkeypatch):
    monkeypatch.setattr(cfg, "load_settings", lambda: GLOBAL)
    # Leerer Blob + leere Skalar-Niche -> globales Profil bleibt wirksam (Single-Channel-Verhalten)
    ch = Channel(name="", config_json="{}")
    c = ch.config()
    assert c["niche"] == "cosmos"
    assert c["caption_highlight"] == "#8533B7"
    assert c["asset_priority"] == ["nasa", "cloudflare", "pexels"]


def test_config_blob_overrides_and_scalar_wins(monkeypatch):
    monkeypatch.setattr(cfg, "load_settings", lambda: GLOBAL)
    ch = Channel(name="fourfifty ocean", niche="deep sea",
                 config_json=json.dumps({"handle": "@fourfiftyocean",
                                         "caption_highlight": "#1CA3C7",
                                         "persona": "abyss guide"}))
    c = ch.config()
    assert c["niche"] == "deep sea"                 # Skalar-Spalte gewinnt
    assert c["handle"] == "@fourfiftyocean"         # Blob-Override
    assert c["caption_highlight"] == "#1CA3C7"      # Blob schlägt global
    assert c["persona"] == "abyss guide"


def test_asset_priority_resolution(monkeypatch):
    monkeypatch.setattr(cfg, "load_settings", lambda: GLOBAL)
    # 1) Blob-Liste gewinnt
    ch = Channel(name="x", config_json=json.dumps({"asset_priority": ["pexels", "cloudflare"]}))
    assert ch.config()["asset_priority"] == ["pexels", "cloudflare"]
    # 2) ohne Blob: CSV-Spalte wird gesplittet
    ch2 = Channel(name="x", asset_priority="pexels, cloudflare", config_json="{}")
    assert ch2.config()["asset_priority"] == ["pexels", "cloudflare"]
    # 3) weder noch: globales settings.asset_priority
    ch3 = Channel(name="x", config_json="{}")
    assert ch3.config()["asset_priority"] == ["nasa", "cloudflare", "pexels"]


def test_brand_prompt_block_per_channel(tmp_path, monkeypatch):
    from backend.pipeline import brand
    monkeypatch.setattr(cfg, "load_settings", lambda: {"brand": {}, "asset_priority": []})
    init_db(tmp_path / "cc.db")
    with get_session() as s:
        ch = Channel(name="fourfifty ocean", niche="deep sea mysteries",
                     config_json=json.dumps({"persona": "abyss guide",
                                             "handle": "@fourfiftyocean"}))
        s.add(ch); s.commit(); s.refresh(ch)
        cid = ch.id
    block = brand.prompt_block(cid)
    assert "deep sea mysteries" in block
    assert "abyss guide" in block
    assert "@fourfiftyocean" in block
    # Ohne channel_id: globaler (leerer) Block -> ""
    assert brand.prompt_block() == ""


def test_due_channels_picks_daily_enabled(tmp_path, monkeypatch):
    from backend import scheduler
    monkeypatch.setattr(cfg, "load_settings", lambda: {"brand": {}, "asset_priority": []})
    init_db(tmp_path / "sched.db")
    with get_session() as s:
        on = Channel(name="on", config_json=json.dumps({"daily_enabled": True, "daily_count": 2}))
        off = Channel(name="off", config_json=json.dumps({"daily_enabled": False}))
        s.add(on); s.add(off); s.commit(); s.refresh(on)
        on_id = on.id
    due = scheduler._due_channels({"daily_count": 3})
    assert (on_id, 2) in due
    # der explizit deaktivierte Channel taucht nicht auf
    assert all(count != 0 for _, count in due)


def test_due_channels_fallback_when_none(tmp_path, monkeypatch):
    from backend import scheduler
    monkeypatch.setattr(cfg, "load_settings", lambda: {"brand": {}, "asset_priority": []})
    init_db(tmp_path / "sched2.db")
    # keine Channels mit daily_enabled -> Fallback auf globalen daily_channel_id
    due = scheduler._due_channels({"daily_channel_id": 22, "daily_count": 3})
    assert due == [(22, 3)]


def test_ideas_brand_block_passthrough(monkeypatch):
    from backend.pipeline import ideas, research
    seen = {}
    monkeypatch.setattr(ideas, "_fetch_trends", lambda niche, limit=15: [])
    monkeypatch.setattr(research, "prompt_block", lambda niche: "")

    def fake_llm(p):
        seen["p"] = p
        return "[]"
    monkeypatch.setattr(ideas, "_llm", fake_llm)
    ideas.generate("deep sea", count=1, brand_block="BRAND PROFILE: fourfifty ocean abyss guide")
    assert "fourfifty ocean abyss guide" in seen["p"]

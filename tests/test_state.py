"""Tests fuer das STATE-Rueckgrat (per-Kanal Lern-Gedaechtnis)."""
import backend.settings as cfg
from backend import db as dbmod
from backend.loop import state


def test_roundtrip_and_clamp(tmp_path):
    dbmod.init_db(tmp_path / "s.db")
    saved = state.update_lessons(1, {
        "winning_hooks": [f"hook {i}" for i in range(10)],   # > _MAX_ITEMS
        "notes": "x" * 999,                                   # > _MAX_NOTES
        "avoid": ["vague superlatives"],
        "n_videos": 12,
    })
    assert len(saved["winning_hooks"]) == state._MAX_ITEMS
    assert len(saved["notes"]) == state._MAX_NOTES
    assert saved["n_videos"] == 12
    got = state.get_lessons(1)
    assert got["avoid"] == ["vague superlatives"] and "updated_at" in got


def test_get_lessons_empty_for_unknown(tmp_path):
    dbmod.init_db(tmp_path / "s.db")
    assert state.get_lessons(999) == {}


def test_prompt_block_inert_when_disabled(monkeypatch, tmp_path):
    dbmod.init_db(tmp_path / "s.db")
    state.update_lessons(2, {"winning_hooks": ["curiosity gap on scale"]})
    monkeypatch.setattr(cfg, "load_settings", lambda: {"loop_state_inject": False})
    assert state.prompt_block(2) == ""


def test_prompt_block_when_enabled(monkeypatch, tmp_path):
    dbmod.init_db(tmp_path / "s.db")
    state.update_lessons(3, {"winning_hooks": ["curiosity gap on scale"],
                             "avoid": ["dry definitions"], "notes": "open mid-tension"})
    monkeypatch.setattr(cfg, "load_settings", lambda: {"loop_state_inject": True})
    block = state.prompt_block(3)
    assert "curiosity gap on scale" in block
    assert "dry definitions" in block and "open mid-tension" in block


def test_prompt_block_none_channel():
    assert state.prompt_block(None) == ""


def test_script_injects_lessons_when_enabled(monkeypatch, tmp_path):
    """End-to-end: aktiviertes STATE-Inject taucht im Skript-Prompt auf."""
    dbmod.init_db(tmp_path / "s.db")
    state.update_lessons(7, {"winning_hooks": ["LESSON-HOOK-MARKER"]})
    from backend.models import VideoItem
    from backend.pipeline import script
    cap = {}
    monkeypatch.setattr(script, "_llm", lambda p: (cap.setdefault("p", p),
        '{"subject":"x","script":"x.","scenes":[],"music_mood":"epic"}')[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    monkeypatch.setattr(cfg, "load_settings",
                        lambda: {"script_freshness": "off", "loop_state_inject": True})
    script.run(VideoItem(id=1, channel_id=7, topic="x", hook_format="curiosity_gap"))
    assert "LESSON-HOOK-MARKER" in cap["p"]


def test_script_no_lessons_when_disabled(monkeypatch, tmp_path):
    dbmod.init_db(tmp_path / "s.db")
    state.update_lessons(8, {"winning_hooks": ["LESSON-HOOK-MARKER"]})
    from backend.models import VideoItem
    from backend.pipeline import script
    cap = {}
    monkeypatch.setattr(script, "_llm", lambda p: (cap.setdefault("p", p),
        '{"subject":"x","script":"x.","scenes":[],"music_mood":"epic"}')[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    monkeypatch.setattr(cfg, "load_settings",
                        lambda: {"script_freshness": "off", "loop_state_inject": False})
    script.run(VideoItem(id=1, channel_id=8, topic="x", hook_format="curiosity_gap"))
    assert "LESSON-HOOK-MARKER" not in cap["p"]

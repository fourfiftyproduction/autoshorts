"""Tests: Script-Judge (Checker) + die gegatete Maker/Checker-Schleife in script.run."""
import json

import pytest

from backend.models import State, VideoItem
from backend.loop.verifier import Judgment
from backend.pipeline import judges, script


# --- Judge selbst ---------------------------------------------------------

def test_judge_script_parses_score_dims_critique(monkeypatch):
    monkeypatch.setattr(judges, "_llm", lambda p: json.dumps(
        {"score": 81, "dims": {"hook": 90, "payoff": 70}, "critique": "tighten the cta"}))
    j = judges.judge_script("Hook. Body. Payoff. Follow.")
    assert isinstance(j, Judgment) and j.ok
    assert j.score == 81 and j.dims["hook"] == 90 and j.critique == "tighten the cta"


def test_judge_script_clamps_and_tolerates_codefence(monkeypatch):
    monkeypatch.setattr(judges, "_llm", lambda p: '```json\n{"score": 140, "dims": {}, "critique": ""}\n```')
    assert judges.judge_script("x").score == 100.0


def test_judge_script_raises_on_garbage(monkeypatch):
    monkeypatch.setattr(judges, "_llm", lambda p: "no json here")
    with pytest.raises(ValueError):
        judges.judge_script("x")


# --- Schleife in script.run ----------------------------------------------

FAKE = json.dumps({
    "subject": "x", "script": "Hook line. Body fact. Payoff. Follow.", "music_mood": "epic",
    "scenes": [{"text": "Hook line.", "shot": "a", "query": "x", "source": "stock"}],
})


def _patch_env(monkeypatch, settings):
    monkeypatch.setattr(script.cfg, "load_settings", lambda: settings)
    monkeypatch.setattr(script.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(script.brand, "load", lambda *a, **k: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")


def test_loop_off_by_default_single_call(monkeypatch):
    """Default (loop_script_judge aus) -> genau ein Maker-Aufruf, kein Judge, kein Log."""
    calls = {"n": 0}

    def maker(p):
        calls["n"] += 1
        return FAKE
    _patch_env(monkeypatch, {"script_freshness": "off"})
    monkeypatch.setattr(script, "_llm", maker)
    # Judge wuerde, falls faelschlich aufgerufen, hart failen:
    monkeypatch.setattr(judges, "_llm", lambda p: (_ for _ in ()).throw(AssertionError("judge called")))
    item = VideoItem(channel_id=1, topic="X")
    assert script.run(item) == State.SCRIPTED
    assert calls["n"] == 1
    assert item.loop_log_json == "{}"


def test_loop_accepts_first_above_bar(monkeypatch):
    _patch_env(monkeypatch, {"script_freshness": "off", "loop_script_judge": True,
                             "script_max_iters": 3, "script_quality_bar": 70})
    monkeypatch.setattr(script, "_llm", lambda p: FAKE)
    monkeypatch.setattr(judges, "_llm", lambda p: '{"score": 88, "dims": {"hook": 90}, "critique": ""}')
    item = VideoItem(channel_id=1, topic="X")
    script.run(item)
    log = json.loads(item.loop_log_json)
    assert log["passed"] is True and log["best_score"] == 88.0 and log["iters"] == 1
    assert "Hook line" in item.script


def test_loop_regenerates_and_keeps_best(monkeypatch):
    drafts = [json.dumps({**json.loads(FAKE), "script": "Weak draft one."}),
              json.dumps({**json.loads(FAKE), "script": "Strong draft two. Follow."})]
    scores = [50, 86]
    _patch_env(monkeypatch, {"script_freshness": "off", "loop_script_judge": True,
                             "script_max_iters": 3, "script_quality_bar": 75})
    monkeypatch.setattr(script, "_llm", lambda p: drafts.pop(0))
    monkeypatch.setattr(judges, "_llm", lambda p: json.dumps({"score": scores.pop(0), "dims": {}, "critique": "punch up the hook"}))
    item = VideoItem(channel_id=1, topic="X")
    script.run(item)
    log = json.loads(item.loop_log_json)
    assert log["iters"] == 2 and log["best_iter"] == 2 and log["passed"] is True
    assert item.script == "Strong draft two. Follow."


def test_loop_failsoft_on_broken_judge(monkeypatch):
    """Judge kaputt -> Skript wird trotzdem akzeptiert (Pipeline laeuft weiter)."""
    _patch_env(monkeypatch, {"script_freshness": "off", "loop_script_judge": True,
                             "script_max_iters": 2, "script_quality_bar": 70})
    monkeypatch.setattr(script, "_llm", lambda p: FAKE)
    monkeypatch.setattr(judges, "_llm", lambda p: "garbage not json")
    item = VideoItem(channel_id=1, topic="X")
    assert script.run(item) == State.SCRIPTED
    assert "Hook line" in item.script
    log = json.loads(item.loop_log_json)
    assert log["passed"] is False        # nie ueber Latte, aber akzeptiert

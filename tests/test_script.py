import json

from backend.models import State, VideoItem
from backend.pipeline import script


FAKE_LLM_JSON = json.dumps({
    "script": "Hook line. Body fact one. Body fact two. Payoff.",
    "scenes": [
        {"text": "Hook line.", "shot": "extreme closeup of glowing AI chip", "source": "generative"},
        {"text": "Body fact one. Body fact two.", "shot": "server room timelapse", "source": "stock"},
        {"text": "Payoff.", "shot": "person amazed looking at phone", "source": "stock"},
    ],
})


def test_run_fills_script_and_storyboard(monkeypatch):
    monkeypatch.setattr(script, "_llm", lambda prompt: FAKE_LLM_JSON)
    item = VideoItem(channel_id=1, topic="AI chips", hook_format="curiosity_gap")
    new_state = script.run(item)
    assert new_state == State.SCRIPTED
    assert "Hook line" in item.script
    scenes = json.loads(item.storyboard_json)
    assert len(scenes) == 3 and scenes[0]["source"] == "generative"


def test_run_tolerates_codefence(monkeypatch):
    monkeypatch.setattr(script, "_llm", lambda p: f"```json\n{FAKE_LLM_JSON}\n```")
    item = VideoItem(channel_id=1, topic="X")
    script.run(item)
    assert len(json.loads(item.storyboard_json)) == 3


def test_music_mood_from_llm(monkeypatch):
    from backend.pipeline import script
    from backend.models import VideoItem
    monkeypatch.setattr(script, "_llm", lambda p: (
        '{"script":"s","scenes":[{"text":"t","shot":"sh","source":"stock"}],'
        '"music_mood":"dark tense"}'))
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    monkeypatch.setattr(script.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(script.brand, "load", lambda *a, **k: {"niche": ""})
    item = VideoItem(channel_id=1, topic="black hole")
    script.run(item)
    assert item.music_mood == "dark tense"


def test_music_mood_heuristic_when_llm_omits(monkeypatch):
    from backend.pipeline import script
    from backend.models import VideoItem
    monkeypatch.setattr(script, "_llm", lambda p: (
        '{"script":"s","scenes":[{"text":"t","shot":"sh","source":"stock"}]}'))
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    monkeypatch.setattr(script.brand, "prompt_block", lambda *a, **k: "")
    monkeypatch.setattr(script.brand, "load", lambda *a, **k: {"niche": ""})
    item = VideoItem(channel_id=1, topic="A black hole devours a star")
    script.run(item)
    assert item.music_mood == "dark cinematic tense"   # 'black hole' -> heuristik


def test_prompt_uses_channel_visual_guide(monkeypatch):
    captured = {}
    monkeypatch.setattr(script, "_llm", lambda p: (captured.setdefault("p", p),
        json.dumps({"script": "hi.", "scenes": [{"text": "hi", "shot": "fish", "source": "stock"}], "music_mood": "calm"}))[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": "", "visual_guide": "OCEAN-VISUAL-GUIDE-MARKER deep sea only"})
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "")
    from backend.models import VideoItem
    script.run(VideoItem(id=1, channel_id=5, topic="octopus", hook_format="curiosity_gap"))
    assert "OCEAN-VISUAL-GUIDE-MARKER" in captured["p"]
    assert "nebula" not in captured["p"].lower()   # no hardcoded space leak for this channel


def test_prompt_defaults_to_space_when_unset(monkeypatch):
    captured = {}
    monkeypatch.setattr(script, "_llm", lambda p: (captured.setdefault("p", p),
        json.dumps({"script": "hi.", "scenes": [], "music_mood": "epic"}))[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})  # no visual_guide
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "")
    from backend.models import VideoItem
    script.run(VideoItem(id=1, channel_id=22, topic="saturn", hook_format="curiosity_gap"))
    assert "nebula" in captured["p"].lower()   # universe keeps the space guidance
    assert "Format:" not in captured["p"]


def test_prompt_includes_format_guide(monkeypatch):
    import json
    from backend.models import VideoItem
    from backend.pipeline import script
    cap = {}
    monkeypatch.setattr(script, "_llm", lambda p: (cap.setdefault("p", p),
        json.dumps({"script": "x.", "scenes": [], "music_mood": "calm"}))[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": "", "format_guide": "ONE-ANIMAL-ARC-MARKER"})
    monkeypatch.setattr(script.freshness, "context", lambda topic, mode: "")
    script.run(VideoItem(id=1, channel_id=5, topic="octopus", hook_format="curiosity_gap"))
    assert "ONE-ANIMAL-ARC-MARKER" in cap["p"]


def test_prompt_mentions_popup_field(monkeypatch):
    cap = {}
    monkeypatch.setattr(script, "_llm", lambda p: (cap.setdefault("p", p),
        json.dumps({"script": "x.", "scenes": [], "music_mood": "calm"}))[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    from backend.models import VideoItem
    script.run(VideoItem(id=1, channel_id=22, topic="saturn", hook_format="curiosity_gap"))
    assert '"popup"' in cap["p"]
    assert "emoji" in cap["p"] and "photo" in cap["p"]


def test_ground_scenes_resets_drifted_query_to_subject():
    scenes = [
        {"text": "so fast it", "shot": "a blur of motion", "query": "fast", "source": "stock"},
        {"text": "survival tricks", "shot": "underwater rocks", "query": "survival", "source": "stock"},
        {"text": "follow for more", "shot": "sweeping reef vista", "query": "ocean", "source": "stock"},
    ]
    out = script._ground_scenes(scenes, "mantis shrimp")
    # generische/fremde Queries -> auf Subjekt zurueckgesetzt
    assert out[0]["query"] == "mantis shrimp"
    assert out[1]["query"] == "mantis shrimp"
    # shot bekommt das Subjekt vorangestellt
    assert out[0]["shot"].startswith("mantis shrimp,")
    # LETZTE Szene (CTA) bleibt unangetastet -> weite Vista
    assert out[2]["query"] == "ocean"
    assert out[2]["shot"] == "sweeping reef vista"


def test_ground_scenes_keeps_query_that_has_subject():
    scenes = [
        {"text": "the claw", "shot": "mantis shrimp claw cocked", "query": "mantis shrimp claw", "source": "stock"},
        {"text": "end", "shot": "vista", "query": "vista", "source": "stock"},
    ]
    out = script._ground_scenes(scenes, "mantis shrimp")
    assert out[0]["query"] == "mantis shrimp claw"   # enthaelt Subjekt -> unveraendert
    assert out[0]["shot"] == "mantis shrimp claw cocked"


def test_ground_scenes_noop_without_subject():
    scenes = [{"text": "a", "shot": "b", "query": "c", "source": "stock"},
              {"text": "d", "shot": "e", "query": "f", "source": "stock"}]
    out = script._ground_scenes([dict(s) for s in scenes], "")
    assert out == scenes   # ohne Subjekt nichts aendern


def test_run_grounds_scenes_with_subject(monkeypatch):
    fake = json.dumps({"subject": "anglerfish", "script": "x.", "music_mood": "dark",
        "scenes": [
            {"text": "it glows", "shot": "a glowing lure in the dark", "query": "bioluminescence", "source": "stock"},
            {"text": "follow", "shot": "open ocean vista", "query": "deep sea", "source": "stock"},
        ]})
    monkeypatch.setattr(script, "_llm", lambda p: fake)
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    from backend.models import VideoItem
    item = VideoItem(id=1, channel_id=30, topic="anglerfish")
    script.run(item)
    scenes = json.loads(item.storyboard_json)
    assert scenes[0]["query"] == "anglerfish"          # drift -> subjekt
    assert scenes[0]["shot"].startswith("anglerfish,")
    assert scenes[1]["query"] == "deep sea"            # CTA unberuehrt


def test_prompt_mentions_subject_lock(monkeypatch):
    cap = {}
    monkeypatch.setattr(script, "_llm", lambda p: (cap.setdefault("p", p),
        json.dumps({"subject": "x", "script": "x.", "scenes": [], "music_mood": "calm"}))[1])
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    from backend.models import VideoItem
    script.run(VideoItem(id=1, channel_id=22, topic="saturn", hook_format="curiosity_gap"))
    assert '"subject"' in cap["p"] and "Subject lock" in cap["p"]


def test_storyboard_preserves_popup(monkeypatch):
    fake = json.dumps({"script": "your mind breaks.", "music_mood": "epic",
        "scenes": [{"text": "your mind breaks", "shot": "brain",
                    "source": "generative",
                    "popup": {"word": "mind", "kind": "emoji", "value": "🤯"}}]})
    monkeypatch.setattr(script, "_llm", lambda p: fake)
    monkeypatch.setattr(script.brand, "prompt_block", lambda cid: "")
    monkeypatch.setattr(script.brand, "load", lambda cid: {"niche": ""})
    monkeypatch.setattr(script.freshness, "context", lambda t, m: "")
    from backend.models import VideoItem
    item = VideoItem(id=1, channel_id=22, topic="x")
    script.run(item)
    scenes = json.loads(item.storyboard_json)
    assert scenes[0]["popup"]["value"] == "🤯"

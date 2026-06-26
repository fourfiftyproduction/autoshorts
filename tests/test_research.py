import pytest


def test_format_block_includes_format_patterns():
    from backend.pipeline import research
    block = research._format_block({"format_patterns": ["one-animal narrative arc", "depth escalation"]}, [])
    assert "Winning formats:" in block
    assert "narrative arc" in block


def test_cache_keeps_multiple_niches(tmp_path, monkeypatch):
    from backend.pipeline import research
    monkeypatch.setattr(research, "CACHE_FILE", tmp_path / "rc.json")
    research._save_cache("the deep ocean", {"prompt_block": "OCEAN"})
    research._save_cache("weird animals", {"prompt_block": "ANIMAL"})
    assert research._load_cache("the deep ocean")["prompt_block"] == "OCEAN"   # not evicted
    assert research._load_cache("weird animals")["prompt_block"] == "ANIMAL"

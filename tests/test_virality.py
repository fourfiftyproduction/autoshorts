import json

from backend.pipeline import ingest, virality


def test_score_empty():
    assert virality.score([]) == []


def test_score_sorts_desc_and_annotates(monkeypatch):
    ideas = [{"topic": "weak generic"}, {"topic": "shocking specific claim"}]
    out_json = json.dumps([{"index": 0, "score": 20, "reason": "generic"},
                           {"index": 1, "score": 88, "reason": "strong hook"}])
    monkeypatch.setattr(virality, "_llm", lambda p: out_json)
    out = virality.score(ideas)
    assert out[0]["topic"] == "shocking specific claim"
    assert out[0]["virality_score"] == 88 and out[0]["virality_reason"] == "strong hook"
    assert out[1]["virality_score"] == 20


def test_score_bad_llm_leaves_unscored(monkeypatch):
    ideas = [{"topic": "a"}, {"topic": "b"}]
    monkeypatch.setattr(virality, "_llm", lambda p: "not json at all")
    out = virality.score(ideas)
    assert all(i["virality_score"] == 0 for i in out)
    assert {i["topic"] for i in out} == {"a", "b"}


def test_ingest_from_text(monkeypatch):
    monkeypatch.setattr(ingest, "_llm",
                        lambda p: '{"topic": "Why X is a trap", "hook_format": "pattern_interrupt"}')
    out = ingest.from_source("Some pasted article body about X being overhyped.")
    assert out["topic"] == "Why X is a trap" and out["hook_format"] == "pattern_interrupt"


def test_ingest_fetches_url(monkeypatch):
    captured = {}
    def fake_fetch(url):
        captured["url"] = url
        return "extracted page text"
    monkeypatch.setattr(ingest, "_fetch", fake_fetch)
    monkeypatch.setattr(ingest, "_llm", lambda p: '{"topic": "t"}')
    out = ingest.from_source("https://example.com/post")
    assert captured["url"] == "https://example.com/post"
    assert out["topic"] == "t" and out["hook_format"] == "curiosity_gap"  # default


def test_ingest_tolerates_single_quoted_json(monkeypatch):
    monkeypatch.setattr(ingest, "_llm", lambda p: "{'topic': 'X is overhyped', 'hook_format': 'direct_address'}")
    out = ingest.from_source("some text")
    assert out["topic"] == "X is overhyped" and out["hook_format"] == "direct_address"


def test_ingest_empty_raises():
    import pytest
    with pytest.raises(ValueError):
        ingest.from_source("   ")


import pytest


@pytest.mark.parametrize("url", [
    "http://localhost/admin",
    "http://127.0.0.1:8000/",
    "http://169.254.169.254/latest/meta-data/",  # cloud metadata
    "http://10.0.0.5/",
    "file:///etc/passwd",
    "ftp://example.com/x",
])
def test_fetch_blocks_ssrf_and_bad_schemes(url):
    with pytest.raises(ValueError):
        ingest._fetch(url)


def test_llm_error_string_raises(monkeypatch):
    """Alle konfigurierten Provider scheitern -> generate() raist (Kette aus backend.llm).
    llm_order wird gepinnt, damit der Test unabhaengig von data/settings.json und von
    spaeter ergaenzten Providern (groq/alibaba) genau die gepatchten Provider laeuft."""
    from backend import llm as router
    monkeypatch.setattr(router.cfg, "load_settings",
                        lambda: {"llm_order": ["claude_cli", "gemini"]})
    monkeypatch.setattr(router, "_gemini",
                        lambda p: (_ for _ in ()).throw(RuntimeError("gemini: Error: 429")))
    monkeypatch.setattr(router, "_claude_cli",
                        lambda p: (_ for _ in ()).throw(RuntimeError("claude_cli: down")))
    with pytest.raises(RuntimeError):
        ingest._llm("hi")


def test_llm_falls_back_to_claude_cli(monkeypatch):
    from backend import llm as router
    monkeypatch.setattr(router.cfg, "load_settings",
                        lambda: {"llm_order": ["gemini", "claude_cli"]})
    monkeypatch.setattr(router, "_gemini",
                        lambda p: (_ for _ in ()).throw(RuntimeError("gemini: 429")))
    monkeypatch.setattr(router, "_claude_cli", lambda p: "fallback ok")
    assert router.generate("hi") == "fallback ok"


def test_score_swallows_llm_error(monkeypatch):
    def boom(p): raise RuntimeError("LLM error: 429")
    monkeypatch.setattr(virality, "_llm", boom)
    out = virality.score([{"topic": "a"}, {"topic": "b"}])
    assert all(i["virality_score"] == 0 for i in out)


def test_gemini_uses_paid_key(monkeypatch):
    """_gemini nutzt den Paid-Key aus Setting gemini_paid_api_key (kein Free-Key/Rotation)."""
    from backend import llm as router
    import backend.vendor.mpt.services.llm as mptllm
    import backend.vendor.mpt.config as mptcfg
    monkeypatch.setattr(router.cfg, "load_settings",
                        lambda: {"gemini_paid_api_key": "paidkey"})
    seen = []

    def fake_gen(prompt):
        seen.append(mptcfg.config.app.get("gemini_api_key"))
        return "real output"

    monkeypatch.setattr(mptllm, "_generate_response", fake_gen)
    assert router._gemini("hi") == "real output"
    assert seen == ["paidkey"]


def test_gemini_no_paid_key_raises(monkeypatch):
    """Kein Paid-Key gesetzt -> RuntimeError, damit der Router auf claude_cli faellt."""
    from backend import llm as router
    monkeypatch.setattr(router.cfg, "load_settings", lambda: {})
    import pytest
    with pytest.raises(RuntimeError):
        router._gemini("hi")


def test_strip_html_removes_tags_and_scripts():
    raw = "<html><script>bad()</script><p>Hello&amp; world</p></html>"
    assert ingest._strip_html(raw) == "Hello& world"


def test_migration_adds_virality_columns(tmp_path):
    from sqlmodel import create_engine, text
    from backend import db as dbmod
    # alte Tabelle ohne virality-Spalten simulieren
    p = tmp_path / "old.db"
    eng = create_engine(f"sqlite:///{p}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE videoitem (id INTEGER PRIMARY KEY, topic TEXT)"))
    dbmod._migrate(eng)
    with eng.begin() as c:
        cols = {row[1] for row in c.execute(text("PRAGMA table_info(videoitem)"))}
    assert "virality_score" in cols and "virality_reason" in cols

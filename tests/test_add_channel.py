# tests/test_add_channel.py
"""Tests fuer add_channel.py — mitgeliefertes Demo-Preset + CLI-Verdrahtung.
Profile liegen in resource/channels/<slug>/channel.toml (Manifest-Cutover)."""
from backend import channels


def test_demo_preset_present():
    """Das mitgelieferte Demo-Preset muss ein Manifest haben."""
    assert "demo" in channels.slugs()


def test_demo_manifest_fields():
    """Demo-Manifest hat die per-Kanal-Felder und kein nasa in asset_priority."""
    m = channels.manifest("demo")
    assert m.get("name")
    assert m.get("visual_guide"), "visual_guide fehlt"
    assert m.get("format_guide"), "format_guide fehlt"
    assert "nasa" not in m.get("asset_priority", [])


def test_add_channel_preset_calls_sync(monkeypatch):
    """--preset <slug> -> channels.sync(slug) aufrufen, rc 0."""
    from scripts.add_channel import main
    synced = {}
    monkeypatch.setattr("backend.channels.sync", lambda slug: (synced.__setitem__("slug", slug), 42)[1])
    rc = main(["--preset", "demo"])
    assert rc == 0
    assert synced["slug"] == "demo"


def test_add_channel_sync_all(monkeypatch):
    """--sync-all -> channels.sync_all() aufrufen."""
    from scripts.add_channel import main
    called = {}
    monkeypatch.setattr("backend.channels.sync_all", lambda: (called.__setitem__("done", True), [1, 2])[1])
    rc = main(["--sync-all"])
    assert rc == 0
    assert called.get("done")

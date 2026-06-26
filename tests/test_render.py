import json

from backend import db
from backend.models import Channel, State, VideoItem
from backend.pipeline import render
from backend import channels


def test_run_orchestrates(monkeypatch, tmp_path):
    db.init_db(tmp_path / "r.db")
    with db.get_session() as s:
        ch = Channel(name="c"); s.add(ch); s.commit()
    monkeypatch.setattr(render, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(render, "_tts", lambda text, voice, path: [("hi", 0.0, 0.5)])
    monkeypatch.setattr(render, "_fetch_assets",
                        lambda scenes, out_dir, prio, style="", cta_generative=False: [(str(tmp_path / "a.mp4"), 5.0)])
    called = {}
    def fake_compose(**kw):
        called.update(kw)
        out = kw["out_path"]; open(out, "wb").write(b"v" * 20000); return out
    monkeypatch.setattr(render, "_compose", fake_compose)
    monkeypatch.setattr(render, "_ensure_sfx", lambda: {})
    monkeypatch.setattr(render, "pick_bgm", lambda seed, mood=None: (None, None))
    # append_outro re-encodes with real ffmpeg; on the fake body.mp4 it dies with
    # "moov atom not found". Stub it to just produce the final path.
    monkeypatch.setattr(render.compose_mod, "append_outro",
                        lambda body, final: (open(final, "wb").write(b"v" * 20000), final)[1])

    item = VideoItem(id=7, channel_id=1, topic="T",
                     script="hi", storyboard_json=json.dumps(
                         [{"text": "hi", "shot": "cat", "source": "stock"}]))
    state = render.run(item)
    assert state == State.RENDERED
    assert item.video_path.endswith("final.mp4")
    assert called["voice_path"].endswith("voice.mp3")


def test_render_stores_music_credit(monkeypatch, tmp_path):
    import json
    from backend import db
    from backend.models import Channel, VideoItem
    from backend.pipeline import render
    db.init_db(tmp_path / "rc.db")
    with db.get_session() as s:
        ch = Channel(name="c"); s.add(ch); s.commit()
    monkeypatch.setattr(render, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(render, "_tts", lambda text, voice, path: [("hi", 0.0, 0.5)])
    monkeypatch.setattr(render, "_fetch_assets",
                        lambda scenes, out_dir, prio, style="", cta_generative=False: [(str(tmp_path / "a.mp4"), 5.0)])
    monkeypatch.setattr(render, "_compose",
                        lambda **kw: (open(kw["out_path"], "wb").write(b"v" * 20000), kw["out_path"])[1])
    monkeypatch.setattr(render, "_ensure_sfx", lambda: {})
    monkeypatch.setattr(render.compose_mod, "append_outro",
                        lambda body, final: (open(final, "wb").write(b"v" * 20000), final)[1])
    monkeypatch.setattr(render, "pick_bgm",
                        lambda seed, mood=None: ("bgm.mp3",
                            {"track": "T", "artist": "B", "license": "CC BY"}))
    item = VideoItem(id=9, channel_id=1, topic="T", script="hi", music_mood="epic",
                     storyboard_json=json.dumps([{"text": "hi", "shot": "c", "source": "stock"}]))
    render.run(item)
    assert item.music_credit == "T|B"


def test_render_threads_channel_watermark(monkeypatch, tmp_path):
    """Kanal mit slug='ocean' -> channels.asset liefert resource/channels/ocean/watermark.png."""
    import json
    from backend import db, channels
    from backend.models import Channel, VideoItem
    from backend.pipeline import render
    db.init_db(tmp_path / "wm.db")
    with db.get_session() as s:
        ch = Channel(name="ocean", slug="ocean")
        s.add(ch); s.commit(); cid = ch.id
    monkeypatch.setattr(render, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(render, "_tts", lambda text, voice, path: [("hi", 0.0, 0.5)])
    monkeypatch.setattr(render, "_fetch_assets", lambda scenes, out_dir, prio, style="", cta_generative=False: [(str(tmp_path / "a.mp4"), 5.0)])
    called = {}
    def fake_compose(**kw):
        called.update(kw); open(kw["out_path"], "wb").write(b"v" * 20000); return kw["out_path"]
    monkeypatch.setattr(render, "_compose", fake_compose)
    monkeypatch.setattr(render, "_ensure_sfx", lambda: {})
    monkeypatch.setattr(render, "pick_bgm", lambda seed, mood=None: (None, None))
    monkeypatch.setattr(render.compose_mod, "append_outro", lambda *a, **k: (open(a[1], "wb").write(b"v"*20000), a[1])[1])
    # Resolver auf eine Fake-Datei lenken, damit asset() truthy zurueckgibt
    fake_wm = str(tmp_path / "watermark.png")
    open(fake_wm, "wb").write(b"\x89PNG")
    monkeypatch.setattr(channels, "asset", lambda slug, kind: fake_wm if kind == "watermark" else None)
    item = VideoItem(id=3, channel_id=cid, topic="T", script="hi",
                     storyboard_json=json.dumps([{"text": "hi", "shot": "fish", "source": "stock"}]))
    render.run(item)
    assert called["watermark_path"] == fake_wm


def test_stock_scene_no_nasa_when_not_in_priority(monkeypatch, tmp_path):
    from backend.pipeline import render
    seen = {}
    monkeypatch.setattr(render, "fetch_clip",
        lambda shot, out, secs, prio, style="", query=None: (seen.__setitem__("prio", prio), str(tmp_path/"c.mp4"))[1])
    render._fetch_assets([{"text": "an octopus", "shot": "octopus", "source": "stock"}],
                         str(tmp_path), ["pexels", "cloudflare"], style="")
    assert "nasa" not in seen["prio"]
    assert seen["prio"][0] == "pexels"


def test_stock_scene_keeps_nasa_first_for_space(monkeypatch, tmp_path):
    from backend.pipeline import render
    seen = {}
    monkeypatch.setattr(render, "fetch_clip",
        lambda shot, out, secs, prio, style="", query=None: (seen.__setitem__("prio", prio), str(tmp_path/"c.mp4"))[1])
    render._fetch_assets([{"text": "saturn", "shot": "Saturn", "source": "stock"}],
                         str(tmp_path), ["nasa", "cloudflare", "pexels"], style="")
    assert seen["prio"][0] == "nasa"


def test_generative_scene_puts_flux_first(monkeypatch, tmp_path):
    """Action/abstrakte Szene -> cloudflare(flux) zuerst, Stock nur als Fallback,
    damit sie nicht auf einem generischen Stock-Clip landet."""
    from backend.pipeline import render
    seen = {}
    monkeypatch.setattr(render, "fetch_clip",
        lambda shot, out, secs, prio, style="", query=None: (seen.__setitem__("prio", prio), str(tmp_path/"c.mp4"))[1])
    render._fetch_assets([{"text": "it strikes", "shot": "mantis shrimp mid-strike",
                           "query": "mantis shrimp", "source": "generative"}],
                         str(tmp_path), ["pexels", "cloudflare"], style="")
    assert seen["prio"][0] == "cloudflare"
    assert "pexels" in seen["prio"]


def test_query_used_for_stock_shot_for_generative(monkeypatch, tmp_path):
    """Stock-Quellen bekommen die kurze query; flux bekommt die volle shot-Beschreibung."""
    from backend.pipeline import assets
    seen = {}
    monkeypatch.setitem(assets.SOURCES, "pexels",
        lambda q, out, secs, style="": seen.__setitem__("pexels_q", q) or str(tmp_path/"p.mp4"))
    monkeypatch.setitem(assets.SOURCES, "cloudflare",
        lambda q, out, secs, style="": seen.__setitem__("cf_q", q) or str(tmp_path/"c.mp4"))
    assets.fetch_clip("mantis shrimp mid-strike close-up", str(tmp_path), 5,
                      ["pexels"], query="mantis shrimp")
    assert seen["pexels_q"] == "mantis shrimp"
    assets.fetch_clip("mantis shrimp mid-strike close-up", str(tmp_path), 5,
                      ["cloudflare"], query="mantis shrimp")
    assert seen["cf_q"] == "mantis shrimp mid-strike close-up"


def test_render_passes_popups_to_compose(monkeypatch, tmp_path):
    import json
    from backend import db
    from backend.models import Channel, VideoItem
    from backend.pipeline import render
    db.init_db(tmp_path / "pop.db")
    with db.get_session() as s:
        ch = Channel(name="c"); s.add(ch); s.commit()
    monkeypatch.setattr(render, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(render, "_tts", lambda text, voice, path: [("mind", 0.3, 0.8)])
    monkeypatch.setattr(render, "_fetch_assets",
                        lambda scenes, out_dir, prio, style="", cta_generative=False: [(str(tmp_path / "a.mp4"), 5.0)])
    sentinel = [object()]
    monkeypatch.setattr(render, "_build_popups", lambda **kw: sentinel)
    called = {}
    monkeypatch.setattr(render, "_compose",
                        lambda **kw: (called.update(kw), open(kw["out_path"], "wb").write(b"v"*20000), kw["out_path"])[2])
    monkeypatch.setattr(render, "_ensure_sfx", lambda: {})
    monkeypatch.setattr(render, "pick_bgm", lambda seed, mood=None: (None, None))
    monkeypatch.setattr(render.compose_mod, "append_outro",
                        lambda body, final: (open(final, "wb").write(b"v"*20000), final)[1])
    item = VideoItem(id=5, channel_id=1, topic="T", script="your mind breaks",
                     storyboard_json=json.dumps(
                         [{"text": "your mind breaks", "shot": "s",
                           "popup": {"word": "mind", "kind": "emoji", "value": "🤯"}}]))
    render.run(item)
    assert called["popups"] is sentinel


def test_render_failsoft_when_build_popups_raises(monkeypatch, tmp_path):
    import json
    from backend import db
    from backend.models import Channel, VideoItem
    from backend.pipeline import render
    db.init_db(tmp_path / "failsoft.db")
    with db.get_session() as s:
        ch = Channel(name="c"); s.add(ch); s.commit()
    monkeypatch.setattr(render, "STORAGE_DIR", tmp_path)
    monkeypatch.setattr(render, "_tts", lambda text, voice, path: [("mind", 0.3, 0.8)])
    monkeypatch.setattr(render, "_fetch_assets",
                        lambda scenes, out_dir, prio, style="", cta_generative=False: [(str(tmp_path / "a.mp4"), 5.0)])
    monkeypatch.setattr(render, "_build_popups",
                        lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    called = {}
    monkeypatch.setattr(render, "_compose",
                        lambda **kw: (called.update(kw), open(kw["out_path"], "wb").write(b"v"*20000), kw["out_path"])[2])
    monkeypatch.setattr(render, "_ensure_sfx", lambda: {})
    monkeypatch.setattr(render, "pick_bgm", lambda seed, mood=None: (None, None))
    monkeypatch.setattr(render.compose_mod, "append_outro",
                        lambda body, final: (open(final, "wb").write(b"v"*20000), final)[1])
    item = VideoItem(id=6, channel_id=1, topic="T", script="your mind breaks",
                     storyboard_json=json.dumps(
                         [{"text": "your mind breaks", "shot": "s",
                           "popup": {"word": "mind", "kind": "emoji", "value": "🤯"}}]))
    state = render.run(item)
    assert state == State.RENDERED
    assert called["popups"] == []


## (Migrations-Invariante fuer universe-Assets entfernt: Resolver-Verhalten ist in
## test_channels.py abgedeckt; Demo-Preset shippt keine Brand-Assets.)

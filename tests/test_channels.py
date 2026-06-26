import tomllib
from pathlib import Path

from backend import channels


def _mk_channel(tmp_path, slug, toml_text, assets=()):
    d = tmp_path / slug
    d.mkdir(parents=True)
    (d / "channel.toml").write_text(toml_text, encoding="utf-8")
    for name in assets:
        (d / name).write_bytes(b"x")
    return d


def test_manifest_reads_toml(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "CHANNELS_DIR", tmp_path)
    _mk_channel(tmp_path, "ocean", 'name = "fourfifty ocean"\ndaily_count = 2\n')
    m = channels.manifest("ocean")
    assert m["name"] == "fourfifty ocean" and m["daily_count"] == 2


def test_manifest_missing_is_failsoft(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "CHANNELS_DIR", tmp_path)
    assert channels.manifest("nope") == {}


def test_asset_resolves_by_convention(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "CHANNELS_DIR", tmp_path)
    _mk_channel(tmp_path, "ocean", 'name="x"\n', assets=["watermark.png", "outro.mp4"])
    assert channels.asset("ocean", "watermark").endswith("watermark.png")
    assert channels.asset("ocean", "outro").endswith("outro.mp4")
    assert channels.asset("ocean", "mark") is None          # nicht vorhanden
    assert channels.asset("ocean", "bogus") is None          # unbekannter kind


def test_slugs_lists_channel_dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(channels, "CHANNELS_DIR", tmp_path)
    _mk_channel(tmp_path, "ocean", 'name="o"\n')
    _mk_channel(tmp_path, "brain", 'name="b"\n')
    assert sorted(channels.slugs()) == ["brain", "ocean"]


def test_sync_merges_manifest_into_db(tmp_path, monkeypatch):
    from backend import db, channels
    from backend.models import Channel
    db.init_db(tmp_path / "sync.db")
    cdir = tmp_path / "ch"
    monkeypatch.setattr(channels, "CHANNELS_DIR", cdir)
    (cdir / "ocean").mkdir(parents=True)
    (cdir / "ocean" / "channel.toml").write_text(
        'name = "fourfifty ocean"\nniche = "deep sea"\n'
        'caption_highlight = "#1CA3C7"\npublish_slots = [13, 18, 21]\n', encoding="utf-8")
    cid = channels.sync("ocean")
    with db.get_session() as s:
        ch = s.get(Channel, cid)
        assert ch.slug == "ocean" and ch.name == "fourfifty ocean"
        conf = ch.config()
        assert conf["caption_highlight"] == "#1CA3C7"
        assert conf["publish_slots"] == [13, 18, 21]
    # idempotent + merge: erneuter sync ueberschreibt einen live-only Key nicht
    with db.get_session() as s:
        ch = s.get(Channel, cid)
        blob = __import__("json").loads(ch.config_json); blob["live_only"] = "keep"
        ch.config_json = __import__("json").dumps(blob); s.add(ch); s.commit()
    channels.sync("ocean")
    with db.get_session() as s:
        assert "keep" in s.get(Channel, cid).config_json


def test_slug_for_name_heuristic():
    assert channels._slug_for_name("fourfifty animal") == "animal"
    assert channels._slug_for_name("FourfiftyUniverse") == "universe"
    assert channels._slug_for_name("fourfifty") == "universe"   # Alt-Name-Alias
    assert channels._slug_for_name("") is None


def test_sync_adopts_slugless_channel_no_duplicate(tmp_path, monkeypatch):
    """Sluglosen Alt-Kanal (Name != Manifest-Name) per Heuristik adoptieren statt
    duplizieren — deckt den universe/animal-Rename-Fall ab."""
    from sqlmodel import select

    from backend import db, channels
    from backend.models import Channel
    db.init_db(tmp_path / "adopt.db")
    # sync() ruft intern init_db() ohne Pfad -> echte DB. Fuer Isolation no-op'en,
    # damit sync auf der tmp-Engine arbeitet.
    monkeypatch.setattr(db, "init_db", lambda *a, **k: None)

    # Alt-Kanal wie in Prod: slug leer, Name folgt dem alten Schema/Alias.
    with db.get_session() as s:
        s.add(Channel(name="fourfifty", slug="", niche="space", config_json="{}"))
        s.add(Channel(name="fourfifty animal", slug="", niche="animals", config_json="{}"))
        s.commit()

    cdir = tmp_path / "ch"
    monkeypatch.setattr(channels, "CHANNELS_DIR", cdir)
    for slug, name in [("universe", "FourfiftyUniverse"), ("animal", "FourfiftyAnimal")]:
        (cdir / slug).mkdir(parents=True)
        (cdir / slug / "channel.toml").write_text(
            f'name = "{name}"\nniche = "n"\n', encoding="utf-8")

    uid = channels.sync("universe")
    aid = channels.sync("animal")

    with db.get_session() as s:
        chans = s.exec(select(Channel)).all()
        assert len(chans) == 2, "kein Duplikat anlegen"
        u = s.get(Channel, uid)
        assert u.slug == "universe" and u.name == "FourfiftyUniverse"
        a = s.get(Channel, aid)
        assert a.slug == "animal" and a.name == "FourfiftyAnimal"

    # idempotent: erneuter sync findet jetzt per slug, legt nichts Neues an
    channels.sync("universe")
    with db.get_session() as s:
        assert len(s.exec(select(Channel)).all()) == 2


# (Regressions-Check gegen die konkreten Live-Preset-Werte entfernt: das Repo
#  shippt nur ein generisches Demo-Preset. sync()-Merge ist oben in
#  test_sync_merges_manifest_into_db self-contained abgedeckt.)

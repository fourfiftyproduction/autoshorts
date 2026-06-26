"""_migrate zieht fehlende Modell-Spalten automatisch nach (model-driven),
damit bestehende Prod-DBs nach Schema-Erweiterungen nicht beim INSERT brechen."""
from sqlmodel import create_engine, text

import backend.models  # noqa: F401  registriert Tabellen in SQLModel.metadata
from backend import db


def _cols(engine, table):
    with engine.begin() as c:
        return {r[1] for r in c.execute(text(f"PRAGMA table_info({table})"))}


def test_migrate_adds_all_missing_videoitem_columns(tmp_path):
    dbp = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{dbp}")
    # Alt-Schema simulieren: videoitem mit nur einem Bruchteil der heutigen Spalten.
    with engine.begin() as c:
        c.execute(text("CREATE TABLE videoitem ("
                       "id INTEGER PRIMARY KEY, channel_id INTEGER, state TEXT, topic TEXT)"))

    db._migrate(engine)

    cols = _cols(engine, "videoitem")
    # Spalten, die historisch per Hand-ALTER nachgezogen werden mussten:
    for expected in ("music_mood", "music_credit", "discord_message_id",
                     "publish_at", "virality_score", "hook_format", "storyboard_json"):
        assert expected in cols, f"{expected} fehlt nach _migrate"


def test_migrate_is_idempotent(tmp_path):
    dbp = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{dbp}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE videoitem ("
                       "id INTEGER PRIMARY KEY, channel_id INTEGER, state TEXT)"))
    db._migrate(engine)
    before = _cols(engine, "videoitem")
    db._migrate(engine)   # zweiter Lauf darf nicht crashen / nichts doppeln
    assert _cols(engine, "videoitem") == before


def test_init_db_on_fresh_then_reopen(tmp_path):
    dbp = tmp_path / "fresh.db"
    db.init_db(dbp)            # frische DB: create_all + _migrate
    assert "music_mood" in _cols(db._engine, "videoitem")
    db.init_db(dbp)            # erneut oeffnen: _migrate muss sauber durchlaufen
    assert "publish_at" in _cols(db._engine, "videoitem")

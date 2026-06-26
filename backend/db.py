from contextlib import contextmanager
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine, text

from backend.settings import DATA_DIR
from backend import models as _models  # noqa: F401  registriert Channel/VideoItem in SQLModel.metadata

_engine = None

# Nachtraegliche Spalten (SQLite ADD COLUMN) -> alte DBs ohne Migrationstool aktuell halten.
_ADD_COLUMNS = {
    "videoitem": {
        "virality_score": "INTEGER DEFAULT 0",
        "virality_reason": "TEXT DEFAULT ''",
        "discord_message_id": "INTEGER",
        "publish_at": "TIMESTAMP",
        "music_mood": "TEXT DEFAULT ''",
        "music_credit": "TEXT DEFAULT ''",
    },
}


def _sqlite_col_decl(col, dialect) -> str:
    """SQLite-Spaltendeklaration aus einer SQLModel/SQLAlchemy-Column ableiten.
    DEFAULT nur fuer einfache Skalar-Python-Defaults (str/int/float/bool); bei
    callable/komplexen Defaults (z.B. default_factory) wird die Spalte nullable
    ohne DB-Default angelegt (das ORM fuellt sie beim INSERT)."""
    parts = [col.type.compile(dialect=dialect)]
    default = getattr(col, "default", None)
    if default is not None and getattr(default, "is_scalar", False):
        val = default.arg
        if isinstance(val, bool):
            parts.append(f"DEFAULT {1 if val else 0}")
        elif isinstance(val, (int, float)):
            parts.append(f"DEFAULT {val}")
        elif isinstance(val, str):
            parts.append("DEFAULT '" + val.replace("'", "''") + "'")
    return " ".join(parts)


def _migrate(engine):
    """Additive Schema-Migration ohne externes Tool: fehlende Spalten per ALTER
    nachziehen. Idempotent (PRAGMA-Check), laeuft bei jedem Start.

    1) Modell-getrieben: jede in SQLModel.metadata registrierte Tabelle gegen die
       echte DB diffen und fehlende Modell-Spalten ergaenzen -> neue VideoItem-/
       Channel-Spalten greifen automatisch, ohne Handpflege.
    2) Explizite Overrides aus _ADD_COLUMNS (Sonderfaelle / Alt-DBs)."""
    with engine.begin() as conn:
        for table_name, table in SQLModel.metadata.tables.items():
            existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})"))}
            if not existing:
                continue   # Tabelle existiert (noch) nicht -> create_all legt sie komplett an
            for col in table.columns:
                if col.name in existing or col.primary_key:
                    continue
                decl = _sqlite_col_decl(col, engine.dialect)
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col.name} {decl}"))
        for table_name, cols in _ADD_COLUMNS.items():
            existing = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table_name})"))}
            for name, decl in cols.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {name} {decl}"))


def init_db(db_path: Path | None = None):
    global _engine
    if db_path is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        db_path = DATA_DIR / "autoshorts.db"
    # timeout = busy_timeout: wartet bei Lock, statt sofort zu failen (Backend + Bot
    # schreiben dieselbe DB aus zwei Prozessen). WAL erlaubt paralleles Lesen/Schreiben.
    _engine = create_engine(f"sqlite:///{db_path}",
                            connect_args={"check_same_thread": False, "timeout": 15})
    with _engine.begin() as conn:
        conn.execute(text("PRAGMA journal_mode=WAL"))
    SQLModel.metadata.create_all(_engine)
    _migrate(_engine)
    return _engine


@contextmanager
def get_session():
    with Session(_engine) as session:
        yield session

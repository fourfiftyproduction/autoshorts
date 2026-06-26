"""Channel anlegen/aktualisieren (Multi-Channel-Seeding).

Legt einen Channel mit pro-Channel-Profil (config_json) an oder aktualisiert einen
bestehenden per --id. Kanal-Profile liegen jetzt als channel.toml in
resource/channels/<slug>/ (single source of truth). --preset <slug> synchronisiert
das Manifest in die DB. --sync-all synchronisiert alle bekannten Slugs.

Beispiele:
  # Alle Kanal-Manifeste in die DB laden:
  python -m scripts.add_channel --sync-all

  # Einzelnen Kanal aus Manifest laden:
  python -m scripts.add_channel --preset ocean

  # Bestehenden fourfifty-universe-Channel (id 22) fuer Multi-Channel scharf schalten:
  python -m scripts.add_channel --id 22 --set daily_enabled=true --set publish_slots=12,17,20

  # Frei:
  python -m scripts.add_channel --name "fourfifty ocean" --niche "deep-sea ..." \
      --voice en-US-BrianMultilingualNeural-Male --set caption_highlight=#1CA3C7

WICHTIG: Separate Google-Accounts pro Kanal (eigenes Cloud-Projekt = eigenes API-Quota).
Jeder Kanal braucht also ein eigenes Client-Secret UND ein eigenes Token. Einmalig:
  1) client_secret_<niche>.json aus dem eigenen Cloud-Projekt nach secrets/ legen
  2) python -m backend.publishers.youtube --login youtube_token_ocean.json client_secret_ocean.json
(die Dateinamen entsprechen youtube_token_path / youtube_client_secret_path im Profil).
"""
import argparse
import json

from backend import channels
from backend.db import get_session, init_db
from backend.models import Channel


def _coerce(v: str):
    """'true'/'false' -> bool; '12,17,20' -> [12,17,20]; sonst String."""
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    if "," in v and all(p.strip().lstrip("-").isdigit() for p in v.split(",") if p.strip()):
        return [int(p) for p in v.split(",") if p.strip()]
    if v.lstrip("-").isdigit():
        return int(v)
    return v


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Channel anlegen/aktualisieren")
    ap.add_argument("--id", type=int, help="bestehenden Channel aktualisieren statt neu anlegen")
    ap.add_argument("--preset", choices=channels.slugs(),
                    help="Kanal-Manifest (resource/channels/<slug>/channel.toml) in DB laden")
    ap.add_argument("--sync-all", action="store_true",
                    help="Alle bekannten Kanal-Manifeste in die DB synchronisieren")
    ap.add_argument("--name")
    ap.add_argument("--niche", default="")
    ap.add_argument("--voice", dest="voice_name")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="config_json-Feld setzen (mehrfach); Werte werden gecoerced")
    a = ap.parse_args(argv)

    # --preset: Manifest -> DB (channels.sync kuemmert sich um Upsert/Merge)
    if a.preset:
        cid = channels.sync(a.preset)
        print(f"channel {cid}: {a.preset} synchronisiert")
        return 0

    # --sync-all: alle Manifeste einlesen
    if a.sync_all:
        ids = channels.sync_all()
        print(f"synchronisiert: {len(ids)} Kanal(Kaenale) {ids}")
        return 0

    # Adhoc-Pfad: --id/--set fuer manuelle Config-Overrides auf bestehenden Channels
    init_db()
    conf_updates: dict = {}
    for kv in a.set:
        if "=" not in kv:
            ap.error(f"--set erwartet KEY=VALUE, bekam: {kv}")
        k, v = kv.split("=", 1)
        conf_updates[k.strip()] = _coerce(v.strip())

    with get_session() as s:
        if a.id is not None:
            ch = s.get(Channel, a.id)
            if ch is None:
                ap.error(f"channel {a.id} nicht gefunden")
            existing = json.loads(ch.config_json or "{}")
            existing.update(conf_updates)
            ch.config_json = json.dumps(existing)
            if a.name:
                ch.name = a.name
            if a.niche:
                ch.niche = a.niche
            if a.voice_name:
                ch.voice_name = a.voice_name
        else:
            name = a.name
            if not name:
                ap.error("--name, --preset oder --sync-all erforderlich")
            niche = a.niche or ""
            ch = Channel(name=name, niche=niche,
                         voice_name=a.voice_name or "en-US-BrianMultilingualNeural-Male",
                         config_json=json.dumps(conf_updates))
            s.add(ch)
        s.commit(); s.refresh(ch)
        print(f"channel {ch.id}: {ch.name}")
        print(json.dumps(ch.config(), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

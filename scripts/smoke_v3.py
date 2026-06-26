"""V3-Smoke: pro Kanal eine echte Tages-Idee aus den NEUEN Quellen erzeugen und das
Top-Item rendern (kein Publish). Testet die ganze neue Kette:
science-feeds (ideas) -> virality -> script (freshness via Jina/Tavily) -> render.
Output: storage/review/<slug>.mp4. Lauf aus autoshorts-v2:
  set PYTHONPATH=. && .venv\\Scripts\\python.exe scripts\\smoke_v3.py
"""
import shutil
import traceback
from pathlib import Path

from sqlmodel import select

from backend import channels, db
from backend.generation import create_ideas
from backend.models import Channel, VideoItem
from backend.pipeline import render, script
from backend.settings import ROOT

OUT = ROOT / "storage" / "review"
OUT.mkdir(parents=True, exist_ok=True)

db.init_db()
channels.sync_all()  # Manifest-Updates (news_feeds, daily_count=3) in die DB ziehen

for slug in channels.slugs():
    print(f"\n========== {slug} ==========", flush=True)
    with db.get_session() as s:
        ch = s.exec(select(Channel).where(Channel.slug == slug)).first()
        if not ch:
            print("  kein Channel-Row -> skip", flush=True)
            continue
        cid = ch.id
    # 1) Ideen aus den neuen Quellen (science-feeds + news + ggf. paper)
    try:
        ids = create_ideas(cid, 3)   # echte Tagesmenge; exercised news_feeds-Grounding
    except Exception as e:
        print(f"  IDEEN FEHLER: {e}", flush=True)
        traceback.print_exc()
        continue
    top = ids[0]   # create_ideas sortiert absteigend nach virality
    with db.get_session() as s:
        it = s.get(VideoItem, top)
        print(f"  topic: {it.topic}  (virality {it.virality_score})", flush=True)
    # 2) Script + 3) Render am Top-Item
    try:
        with db.get_session() as s:
            it = s.get(VideoItem, top)
            script.run(it)
            print(f"  script: {it.script[:90]}...", flush=True)
            render.run(it)
            s.add(it)
            s.commit()
            vp = it.video_path
    except Exception as e:
        print(f"  RENDER FEHLER: {e}", flush=True)
        traceback.print_exc()
        continue
    if vp and Path(vp).exists():
        dst = OUT / f"{slug}.mp4"
        shutil.copyfile(vp, dst)
        print(f"  OK {Path(vp).stat().st_size/1e6:.1f}MB -> {dst}", flush=True)
    else:
        print("  KEIN VIDEO erzeugt", flush=True)

print("\nV3-Smoke fertig.", flush=True)

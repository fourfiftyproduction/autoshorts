"""Voller E2E: ideas(RSS)->virality-score->script(+Frische)->render->meta->YouTube(private).
Faehrt alle Stufen direkt (Gates ignoriert). Upload privacy aus settings.json (private)."""
import json
import sys
from pathlib import Path

from backend import db
from backend import settings as cfg
from backend.db import get_session
from backend.models import Channel, State, VideoItem
from backend.pipeline import ideas, publish, render, script, virality

NICHE = sys.argv[1] if len(sys.argv) > 1 else "AI productivity tools"


def main():
    db.init_db()
    with get_session() as s:
        ch = Channel(name="e2e_full", niche=NICHE, language="en",
                     voice_name="en-US-BrianMultilingualNeural-Male")
        s.add(ch); s.commit(); s.refresh(ch); ch_id = ch.id

    print(f"=== IDEAS (niche={NICHE!r}) ===", flush=True)
    idea_list = virality.score(ideas.generate(NICHE, count=4))
    for i in idea_list:
        print(f"  {i['virality_score']:3d}  {i['topic'][:55]}", flush=True)
    top = idea_list[0]
    print(f"PICKED (score {top['virality_score']}): {top['topic']}", flush=True)

    with get_session() as s:
        item = VideoItem(channel_id=ch_id, state=State.IDEA, topic=top["topic"],
                         hook_format=top.get("hook_format", "curiosity_gap"),
                         virality_score=top.get("virality_score", 0),
                         virality_reason=top.get("virality_reason", ""))
        s.add(item); s.commit(); s.refresh(item); item_id = item.id

    print("\n=== SCRIPT ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        script.run(item); s.add(item); s.commit()
        print(item.script, flush=True)

    print("\n=== RENDER ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        render.run(item); s.add(item); s.commit()
        vp = item.video_path
    sz = Path(vp).stat().st_size if vp and Path(vp).exists() else 0
    print(f"VIDEO: {vp}  ({sz/1024/1024:.2f} MB)", flush=True)

    print(f"\n=== PUBLISH (youtube, privacy={cfg.load_settings().get('publish_privacy')}) ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        publish.run(item); s.add(item); s.commit()
        pub = json.loads(item.published_json)
    for plat, res in pub.items():
        print(f"  {plat}: {res}", flush=True)
    ok = any(str(r).startswith("http") for r in pub.values())
    print("E2E FULL DONE" if ok else "E2E PUBLISH FAILED", flush=True)


if __name__ == "__main__":
    main()

"""Paper-URL E2E: ingest(URL)->virality->script(+brand+frische)->render->YouTube(private)."""
import json
import sys
from pathlib import Path

from backend import db
from backend import settings as cfg
from backend.db import get_session
from backend.models import Channel, State, VideoItem
from backend.pipeline import ingest, publish, render, script, virality

URL = sys.argv[1] if len(sys.argv) > 1 else "https://arxiv.org/abs/2303.08774"


def main():
    db.init_db()
    with get_session() as s:
        ch = Channel(name="the_abstract", niche="scientific research", language="en",
                     voice_name="en-US-BrianMultilingualNeural-Male")
        s.add(ch); s.commit(); s.refresh(ch); ch_id = ch.id

    print(f"=== INGEST (paper URL) ===\n{URL}", flush=True)
    idea = virality.score([ingest.from_source(URL)])[0]
    print(f"TOPIC (score {idea['virality_score']}): {idea['topic']}", flush=True)
    print(f"hook: {idea.get('hook_format')}", flush=True)

    with get_session() as s:
        item = VideoItem(channel_id=ch_id, state=State.IDEA, topic=idea["topic"],
                         hook_format=idea.get("hook_format", "curiosity_gap"),
                         virality_score=idea.get("virality_score", 0),
                         virality_reason=idea.get("virality_reason", ""))
        s.add(item); s.commit(); s.refresh(item); item_id = item.id

    print("\n=== SCRIPT (on-brand) ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        script.run(item); s.add(item); s.commit()
        print(item.script, flush=True)

    print("\n=== RENDER ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        render.run(item); s.add(item); s.commit(); vp = item.video_path
    sz = Path(vp).stat().st_size if vp and Path(vp).exists() else 0
    print(f"VIDEO: {vp}  ({sz/1024/1024:.2f} MB)", flush=True)

    print(f"\n=== PUBLISH (youtube, {cfg.load_settings().get('publish_privacy')}) ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        publish.run(item); s.add(item); s.commit()
        pub = json.loads(item.published_json)
    for plat, res in pub.items():
        print(f"  {plat}: {res}", flush=True)
    print("PAPER E2E DONE" if any(str(r).startswith("http") for r in pub.values())
          else "PAPER E2E PUBLISH FAILED", flush=True)


if __name__ == "__main__":
    main()

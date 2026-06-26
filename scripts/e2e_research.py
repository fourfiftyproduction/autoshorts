"""Research-getriebener E2E: Plattform-Research (YT/TikTok/IG) -> Ideen ->
Virality-Score -> Skript -> Render -> Meta -> YouTube-Upload.
Faehrt alle Stufen direkt (Gates ignoriert). Upload-Privacy aus settings.json.
Aufruf:  python -m scripts.e2e_research ["niche"]  (default: Brand-Niche)
"""
import json
import sys
from pathlib import Path

from backend import db
from backend import settings as cfg
from backend.db import get_session
from backend.models import Channel, State, VideoItem
from backend.pipeline import brand, ideas, publish, render, research, script, virality

NICHE = sys.argv[1] if len(sys.argv) > 1 else (brand.load().get("niche")
                                               or "AI and science explained")


def main():
    db.init_db()

    print(f"=== RESEARCH (niche={NICHE!r}) ===", flush=True)
    r = research.run(NICHE)
    for v in r.get("yt_top", [])[:6]:
        print(f"  {v['views']:>12,} views | {v['title'][:62]}", flush=True)
    if r.get("tiktok_hashtags"):
        print("  tiktok:", " ".join(f"#{t}" for t in r["tiktok_hashtags"][:8]), flush=True)
    p = r.get("patterns", {})
    if p.get("summary"):
        print(f"  insight: {p['summary']}", flush=True)

    with get_session() as s:
        ch = Channel(name="e2e_research", niche=NICHE, language="en",
                     voice_name="en-US-BrianMultilingualNeural-Male")
        s.add(ch); s.commit(); s.refresh(ch); ch_id = ch.id

    print("\n=== IDEAS + VIRALITY ===", flush=True)
    idea_list = virality.score(ideas.generate(NICHE, count=5), niche=NICHE)
    for i in idea_list:
        print(f"  {i['virality_score']:3d}  {i['topic'][:60]}", flush=True)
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

    privacy = cfg.load_settings().get("publish_privacy")
    print(f"\n=== PUBLISH (privacy={privacy}) ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        publish.run(item); s.add(item); s.commit()
        pub = json.loads(item.published_json)
        meta = json.loads(item.publish_meta_json or "{}")
    yt_meta = meta.get("youtube", {})
    print(f"  title: {yt_meta.get('title', '')}", flush=True)
    for plat, res in pub.items():
        print(f"  {plat}: {res}", flush=True)
    ok = any(str(x).startswith("http") for x in pub.values())
    print("E2E RESEARCH DONE" if ok else "E2E PUBLISH FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

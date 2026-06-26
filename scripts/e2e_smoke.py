"""E2E-Smoke: ideas(RSS) -> script(+Frische) -> render -> final.mp4. Echtes viral Topic."""
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONPATH", str(Path(__file__).resolve().parent.parent))

from backend import db
from backend import settings as cfg
from backend.models import Channel, State, VideoItem
from backend.pipeline import ideas, render, script

NICHE = sys.argv[1] if len(sys.argv) > 1 else "AI productivity tools"


def main():
    db.init_db()
    # Channel (englische Stimme fuer englisches Skript)
    from backend.db import get_session
    with get_session() as s:
        ch = Channel(name="e2e", niche=NICHE, language="en",
                     voice_name="en-US-BrianMultilingualNeural-Male")
        s.add(ch); s.commit(); s.refresh(ch)
        ch_id = ch.id

    # 1) IDEAS (RSS-grounded) -> echtes aktuelles Topic
    print(f"=== IDEAS (niche={NICHE!r}) ===", flush=True)
    ideas_list = ideas.generate(NICHE, count=3)
    top = ideas_list[0]
    print("picked:", top, flush=True)

    with get_session() as s:
        item = VideoItem(channel_id=ch_id, state=State.IDEA,
                         topic=top["topic"], hook_format=top.get("hook_format", "curiosity_gap"))
        s.add(item); s.commit(); s.refresh(item)
        item_id = item.id

    # Frische-Beweis: Prompt mitschneiden
    captured = {}
    real_llm = script._llm
    def spy(prompt):
        captured["prompt"] = prompt
        return real_llm(prompt)
    script._llm = spy

    # 2) SCRIPT (+Frische)
    print("\n=== SCRIPT (freshness=%s) ===" % cfg.load_settings().get("script_freshness"), flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        script.run(item)
        s.add(item); s.commit()
        scr, sb = item.script, item.storyboard_json
    fresh_lines = [l for l in captured["prompt"].splitlines()
                   if l.startswith("- ") or l.startswith("Today is")]
    print("FRESHNESS injected into prompt:", flush=True)
    for l in fresh_lines[:8]:
        print("   ", l, flush=True)
    print("\nSCRIPT:\n", scr, flush=True)
    print("\nSCENES:", len(json.loads(sb)), flush=True)

    # 3) RENDER -> final.mp4
    print("\n=== RENDER ===", flush=True)
    with get_session() as s:
        item = s.get(VideoItem, item_id)
        render.run(item)
        s.add(item); s.commit()
        vp = item.video_path
    sz = Path(vp).stat().st_size if vp and Path(vp).exists() else 0
    print(f"VIDEO: {vp}  ({sz/1024/1024:.2f} MB)", flush=True)
    print("E2E DONE" if sz > 0 else "E2E NO VIDEO", flush=True)


if __name__ == "__main__":
    main()

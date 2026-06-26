import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlmodel import select

from backend import settings as cfg
from backend.db import get_session, init_db
from backend.models import Channel, State, VideoItem
from backend.statemachine import TransitionError, approve, can_retry

@asynccontextmanager
async def _lifespan(app: FastAPI):
    # Ersetzt das deprecated @app.on_event("startup"): DB-Init + Worker- und
    # Scheduler-Loop als Background-Tasks starten. Beide per Env abschaltbar.
    from backend import db as _db
    if _db._engine is None:
        init_db()
    import os
    if os.environ.get("AUTOSHORTS_NO_WORKER") != "1":
        import asyncio
        from backend.worker import worker_loop
        asyncio.get_running_loop().create_task(worker_loop())
    if os.environ.get("AUTOSHORTS_NO_SCHEDULER") != "1":
        import asyncio
        from backend.scheduler import scheduler_loop
        asyncio.get_running_loop().create_task(scheduler_loop())
    yield


app = FastAPI(title="AutoShorts V4", lifespan=_lifespan)


class ChannelIn(BaseModel):
    name: str
    niche: str = ""
    language: str = "en"
    voice_name: str = "en-US-BrianMultilingualNeural-Male"
    asset_priority: str = ""
    config_json: str = "{}"


class ItemIn(BaseModel):
    channel_id: int
    topic: str
    hook_format: str = ""


class ItemPatch(BaseModel):
    state: str | None = None
    prev_state: str | None = None
    script: str | None = None
    storyboard_json: str | None = None
    publish_meta_json: str | None = None


class RejectIn(BaseModel):
    reason: str = ""


@app.get("/api/settings")
def get_settings():
    return cfg.load_settings()


@app.put("/api/settings")
def put_settings(s: dict):
    cfg.save_settings(s)
    return s


@app.post("/api/channels")
def create_channel(c: ChannelIn):
    with get_session() as s:
        ch = Channel(**c.model_dump())
        s.add(ch); s.commit(); s.refresh(ch)
        return ch


@app.get("/api/channels")
def list_channels():
    with get_session() as s:
        return s.exec(select(Channel)).all()


class ChannelPatch(BaseModel):
    name: str | None = None
    niche: str | None = None
    voice_name: str | None = None
    asset_priority: str | None = None
    config: dict | None = None   # gemergt in config_json (brand/publish_slots/daily_* etc.)


@app.patch("/api/channels/{channel_id}")
def patch_channel(channel_id: int, p: ChannelPatch):
    """Kanal-Settings aus dem Web editieren: Skalar-Spalten + Merge in config_json."""
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if not ch:
            raise HTTPException(404)
        data = p.model_dump(exclude_none=True)
        cfg_patch = data.pop("config", None)
        for k, v in data.items():
            setattr(ch, k, v)
        if cfg_patch:
            blob = json.loads(ch.config_json or "{}")
            blob.update(cfg_patch)
            ch.config_json = json.dumps(blob, ensure_ascii=False)
        s.add(ch); s.commit(); s.refresh(ch)
        return ch


_PUBLISHED_STATES = (State.PUBLISHED, State.SCHEDULED)


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


@app.get("/api/overview")
def overview():
    """Alle Kanaele mit Aggregaten fuers Control-Panel (eine Kachel pro Kanal)."""
    from backend.control import slots as slotmod
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=24)
    s_set = cfg.load_settings()
    with get_session() as s:
        channels = s.exec(select(Channel)).all()
        items = s.exec(select(VideoItem)).all()
    by_ch: dict[int, list] = {}
    for it in items:
        by_ch.setdefault(it.channel_id, []).append(it)
    out = []
    for ch in channels:
        its = by_ch.get(ch.id, [])
        conf = ch.config()
        state_counts: dict[str, int] = {}
        for it in its:
            state_counts[it.state] = state_counts.get(it.state, 0) + 1
        scored = [it.virality_score for it in its if it.virality_score]
        published = [it for it in its if it.state in _PUBLISHED_STATES]
        published_24h = sum(1 for it in published
                            if _as_utc(it.publish_at or it.updated_at) >= cutoff)
        last = max(published, key=lambda it: _as_utc(it.publish_at or it.updated_at),
                   default=None)
        last_published = None
        if last is not None:
            url = ""
            try:
                yt = json.loads(last.published_json or "{}").get("youtube", "")
                url = yt if str(yt).startswith("http") else ""
            except (ValueError, TypeError):
                pass
            last_published = {"topic": last.topic, "url": url,
                              "at": _as_utc(last.publish_at or last.updated_at).isoformat()}
        sl = conf.get("publish_slots") or s_set.get("publish_slots")
        tz = conf.get("publish_tz") or s_set.get("publish_tz")
        occupied = [it.publish_at for it in its
                    if it.state == State.SCHEDULED and it.publish_at]
        try:
            next_at = slotmod.next_publish_at(now, slots=sl, tz=tz, scheduled=occupied).isoformat()
        except Exception:
            next_at = None
        failed = state_counts.get(State.FAILED, 0)
        # Reconcile-Wahrheit (von youtube_sync gesetzt): echte online/deleted-Zahlen.
        yt_online = sum(1 for it in its if it.youtube_state == "public")
        yt_deleted = sum(1 for it in its if it.youtube_state == "deleted")
        out.append({
            "id": ch.id, "name": ch.name, "slug": ch.slug, "niche": ch.niche,
            "total": len(its), "state_counts": state_counts,
            "avg_virality": round(sum(scored) / len(scored)) if scored else 0,
            "published_24h": published_24h, "last_published": last_published,
            "next_publish_at": next_at,
            "daily_enabled": bool(conf.get("daily_enabled", s_set.get("daily_enabled", False))),
            "daily_count": int(conf.get("daily_count", s_set.get("daily_count", 0)) or 0),
            "failed": failed, "health": "warn" if failed else "ok",
            "youtube": {"online": yt_online,
                        "scheduled": state_counts.get(State.SCHEDULED, 0),
                        "deleted": yt_deleted},
        })
    return out


@app.post("/api/youtube/reconcile")
def youtube_reconcile():
    """Manueller Reconcile DB<->YouTube-Wahrheit: raeumt Drift (scheduled->published,
    YT-geloeschte Videos->expired) + schreibt echten privacyStatus/publishAt mit.
    Fail-soft pro Kanal."""
    from backend.youtube_sync import reconcile_all
    return reconcile_all()


@app.post("/api/youtube/stats")
def youtube_stats():
    """Lifetime-Stats (views/likes/comments) aller Kanaele jetzt holen. Fail-soft."""
    from backend.youtube_sync import collect_stats_all
    return collect_stats_all()


@app.post("/api/youtube/analytics")
def youtube_analytics():
    """Analytics (Retention/CTR/Impressions/Subs, ~48h Lag) aller Kanaele holen. Fail-soft."""
    from backend.youtube_sync import collect_analytics_all
    return collect_analytics_all()


@app.get("/api/analytics/overview")
def analytics_overview():
    """Aggregiertes Dashboard-Read-Model: Totals + Per-Kanal-Kacheln + Top-Videos."""
    from backend import analytics
    return analytics.overview()


@app.get("/api/analytics/video/{video_id}")
def analytics_video(video_id: int):
    """Per-Video-Detail inkl. View-Zeitreihe."""
    from backend import analytics
    d = analytics.video_detail(video_id)
    if not d:
        raise HTTPException(404)
    return d


@app.post("/api/items")
def create_item(i: ItemIn):
    with get_session() as s:
        item = VideoItem(**i.model_dump())
        s.add(item); s.commit(); s.refresh(item)
        return item


@app.get("/api/items")
def list_items():
    with get_session() as s:
        return s.exec(select(VideoItem)).all()


def _get(s, item_id: int) -> VideoItem:
    item = s.get(VideoItem, item_id)
    if not item:
        raise HTTPException(404)
    return item


@app.patch("/api/items/{item_id}")
def patch_item(item_id: int, p: ItemPatch):
    with get_session() as s:
        item = _get(s, item_id)
        for k, v in p.model_dump(exclude_none=True).items():
            setattr(item, k, v)
        item.updated_at = datetime.now(timezone.utc)
        s.add(item); s.commit(); s.refresh(item)
        return item


@app.post("/api/items/{item_id}/approve")
def approve_item(item_id: int):
    gates = cfg.load_settings()["gates"]
    with get_session() as s:
        item = _get(s, item_id)
        try:
            nxt = approve(item.state)
        except TransitionError as e:
            raise HTTPException(409, str(e))
        # deaktiviertes Folge-Gate ueberspringen
        if nxt == State.PUBLISH_APPROVAL and not gates["publish_approval"]:
            nxt = State.PUBLISHING
        if item.state == State.VIDEO_REVIEW and item.publish_meta_json in ("", "{}"):
            from backend.pipeline.publishmeta import generate as _gen_meta
            try:
                item.publish_meta_json = json.dumps(
                    _gen_meta(item.topic, item.script, item.music_credit,
                              asset_credits=item.asset_credits))
            except Exception as e:
                # Meta-Generierung darf Approve nicht blockieren; publish.run generiert notfalls selbst
                from loguru import logger
                logger.warning(f"publish meta pregen failed: {e}")
        item.state = nxt
        item.updated_at = datetime.now(timezone.utc)
        s.add(item); s.commit(); s.refresh(item)
        return item


@app.post("/api/items/{item_id}/reject")
def reject_item(item_id: int, r: RejectIn):
    with get_session() as s:
        item = _get(s, item_id)
        item.prev_state = item.state
        item.state = State.FAILED
        item.error_message = r.reason
        item.updated_at = datetime.now(timezone.utc)
        s.add(item); s.commit(); s.refresh(item)
        return item


@app.post("/api/items/{item_id}/retry")
def retry_item(item_id: int):
    with get_session() as s:
        item = _get(s, item_id)
        if not can_retry(item.state):
            raise HTTPException(409, "not in failed state")
        item.state = item.prev_state or State.IDEA
        item.error_message = ""
        item.updated_at = datetime.now(timezone.utc)
        s.add(item); s.commit(); s.refresh(item)
        return item


@app.delete("/api/items/{item_id}")
def delete_item(item_id: int):
    import shutil
    with get_session() as s:
        item = _get(s, item_id)
        s.delete(item); s.commit()
    item_dir = cfg.STORAGE_DIR / str(item_id)
    if item_dir.exists():
        shutil.rmtree(item_dir, ignore_errors=True)
    return {"deleted": item_id}


@app.post("/api/channels/{channel_id}/generate_ideas")
def generate_ideas(channel_id: int, count: int = 5):
    from backend.generation import GenerationError, create_ideas
    try:
        ids = create_ideas(channel_id, count)
    except GenerationError as e:
        if "not found" in str(e):
            raise HTTPException(404, str(e))
        raise HTTPException(502, str(e))
    with get_session() as s:
        return [s.get(VideoItem, i) for i in ids]


class IngestIn(BaseModel):
    source: str  # URL oder roher Text


@app.post("/api/channels/{channel_id}/ingest")
def ingest_source(channel_id: int, body: IngestIn):
    from backend.pipeline import ingest, virality
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if not ch:
            raise HTTPException(404)
        try:
            idea = ingest.from_source(body.source)
        except (ValueError, RuntimeError, json.JSONDecodeError, httpx.HTTPError) as e:
            raise HTTPException(502, f"ingest failed: {e}")
        idea = virality.score([idea], niche=ch.niche or ch.name)[0]
        it = VideoItem(channel_id=channel_id, topic=idea["topic"],
                       hook_format=idea.get("hook_format", ""),
                       virality_score=idea.get("virality_score", 0),
                       virality_reason=idea.get("virality_reason", ""))
        s.add(it); s.commit(); s.refresh(it)
        return it


from fastapi.responses import FileResponse


@app.get("/media/{item_id}")
def media(item_id: int):
    with get_session() as s:
        item = _get(s, item_id)
    if not item.video_path or not Path(item.video_path).exists():
        raise HTTPException(404)
    return FileResponse(item.video_path, media_type="video/mp4")


# Frontend (existiert erst nach Milestone 4 — Mount nur wenn gebaut)
_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")

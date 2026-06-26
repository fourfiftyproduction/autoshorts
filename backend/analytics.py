"""Read-Model fuers Analytics-Dashboard: aggregiert VideoItem + VideoStat +
VideoStatSnapshot zu Kanal-/Video-Kacheln + View-Zeitreihen. Reine Lesepfade
(nur DB, kein Netzwerk), damit die Endpoints duenn + die Aggregation testbar bleibt.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlmodel import select

from backend.db import get_session
from backend.models import Channel, State, VideoItem, VideoStat, VideoStatSnapshot

# Pipeline-Zustaende, die als "in Arbeit" (draft) zaehlen.
_DRAFT = {State.IDEA, State.SCRIPTED, State.SCRIPT_REVIEW, State.RENDERING,
          State.RENDERED, State.VIDEO_REVIEW, State.PUBLISH_APPROVAL,
          State.PUBLISHING, State.AWAITING_APPROVAL}
_FAILED = {State.FAILED, State.REJECTED, State.EXPIRED}


def overview(days: int = 28, top: int = 50) -> dict:
    """Eine Payload fuers Dashboard: globale Totals + Per-Kanal-Kacheln (mit
    28-Tage-View-Sparkline) + Top-Videos-Tabelle."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    with get_session() as s:
        channels = s.exec(select(Channel)).all()
        items = s.exec(select(VideoItem)).all()
        stats = {vs.video_id: vs for vs in s.exec(select(VideoStat)).all()}
        snaps = s.exec(select(VideoStatSnapshot).where(VideoStatSnapshot.ts >= since)).all()

    items_by_ch: dict[int, list] = defaultdict(list)
    for it in items:
        items_by_ch[it.channel_id].append(it)
    snaps_by_vid: dict[int, list] = defaultdict(list)
    for sn in snaps:
        snaps_by_vid[sn.video_id].append(sn)

    chans = []
    tot_views = tot_subs = tot_live = tot_sched = 0
    all_ret: list = []
    all_ctr: list = []
    as_of = None
    video_rows: list = []

    for ch in channels:
        its = items_by_ch.get(ch.id, [])
        online = sched = draft = failed = deleted = 0
        c_views = c_likes = c_subs = 0
        c_ret: list = []
        c_ctr: list = []
        series_vids: list = []
        for it in its:
            if it.youtube_state == "deleted":
                deleted += 1
            elif _is_online(it):
                online += 1
            elif it.state == State.SCHEDULED:
                sched += 1
            elif it.state in _FAILED:
                failed += 1
            elif it.state in _DRAFT:
                draft += 1
            vs = stats.get(it.id)
            if vs is not None:
                c_views += vs.views or 0
                c_likes += vs.likes or 0
                c_subs += vs.subscribers_gained or 0
                if vs.avg_view_pct is not None:
                    c_ret.append(vs.avg_view_pct)
                if vs.ctr is not None:
                    c_ctr.append(vs.ctr)
                if vs.analytics_at and (as_of is None or vs.analytics_at > as_of):
                    as_of = vs.analytics_at
                series_vids.append(it.id)
                video_rows.append(_video_row(it, vs, ch))
            elif _is_online(it) or it.state == State.SCHEDULED:
                video_rows.append(_video_row(it, None, ch))
        spark = _series([sn for vid in series_vids for sn in snaps_by_vid.get(vid, [])], days, now)
        chans.append({
            "id": ch.id, "name": ch.name, "slug": ch.slug,
            "online": online, "scheduled": sched, "draft": draft,
            "failed": failed, "deleted": deleted,
            "views": c_views, "likes": c_likes, "subs": c_subs,
            "avg_retention": _avg(c_ret, 1), "avg_ctr": _avg(c_ctr, 2),
            "spark": spark,
        })
        tot_views += c_views
        tot_subs += c_subs
        tot_live += online
        tot_sched += sched
        all_ret += c_ret
        all_ctr += c_ctr

    video_rows.sort(key=lambda r: r["views"], reverse=True)
    return {
        "as_of": as_of.isoformat() if as_of else None,
        "totals": {
            "views": tot_views, "subs": tot_subs, "live": tot_live, "scheduled": tot_sched,
            "avg_retention": _avg(all_ret, 1), "avg_ctr": _avg(all_ctr, 2),
            "channels": len(channels),
        },
        "channels": chans,
        "videos": video_rows[:top],
    }


def video_detail(video_id: int) -> dict:
    """Eine Video-Zeile + komplette View-Zeitreihe (fuer den Drilldown)."""
    with get_session() as s:
        it = s.get(VideoItem, video_id)
        if it is None:
            return {}
        vs = s.get(VideoStat, video_id)
        ch = s.get(Channel, it.channel_id)
        snaps = s.exec(
            select(VideoStatSnapshot)
            .where(VideoStatSnapshot.video_id == video_id)
            .order_by(VideoStatSnapshot.ts)
        ).all()
    return {
        **_video_row(it, vs, ch),
        "series": [{"t": sn.ts.date().isoformat(), "v": sn.views} for sn in snaps],
    }


# ---------- intern ----------

def _is_online(it: VideoItem) -> bool:
    """Reconcile-Wahrheit bevorzugt; vor dem ersten Reconcile Fallback auf State."""
    return it.youtube_state == "public" or it.state == State.PUBLISHED


def _yt_url(it: VideoItem) -> str:
    try:
        u = json.loads(it.published_json or "{}").get("youtube", "")
    except (ValueError, TypeError):
        return ""
    return u if str(u).startswith("http") else ""


def _video_row(it: VideoItem, vs, ch) -> dict:
    return {
        "id": it.id, "channel_id": it.channel_id,
        "channel_slug": (ch.slug or ch.name) if ch else "",
        "topic": it.topic, "state": it.state, "youtube_state": it.youtube_state,
        "url": _yt_url(it),
        "views": (vs.views if vs else 0) or 0,
        "likes": (vs.likes if vs else 0) or 0,
        "comments": (vs.comments if vs else 0) or 0,
        "retention": vs.avg_view_pct if vs else None,
        "ctr": vs.ctr if vs else None,
        "subs": vs.subscribers_gained if vs else None,
        "publish_at": it.publish_at.isoformat() if it.publish_at else None,
    }


def _series(snaps: list, days: int, now: datetime | None = None) -> list:
    """Kanal-Views ueber die Zeit: pro Video tagweise forward-filled (Videos haben
    nicht jeden Tag einen Snapshot), dann pro Tag ueber alle Videos summiert ->
    monoton steigende Wachstumskurve ohne Loecher."""
    if not snaps:
        return []
    now = now or datetime.now(timezone.utc)
    per: dict[int, dict] = defaultdict(dict)
    for sn in snaps:
        per[sn.video_id][sn.ts.date()] = sn.views
    today = now.date()
    axis = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    last = {vid: 0 for vid in per}
    out = []
    for d in axis:
        total = 0
        for vid in per:
            if d in per[vid]:
                last[vid] = per[vid][d]
            total += last[vid]
        out.append({"t": d.isoformat(), "v": total})
    return out


def _avg(xs: list, nd: int):
    return round(sum(xs) / len(xs), nd) if xs else None

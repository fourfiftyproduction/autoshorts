"""Reconciliation DB <-> YouTube-Wahrheit (+ spaeter Stats/Analytics-Polling).

Die DB driftet von YouTube ab: YT-seitige Loeschungen und publishAt-Flips
(private->public) werden sonst nie zurueckgespiegelt. Dieses Modul holt die echte
Wahrheit per Data API und schreibt sie in die DB zurueck.

Aufbau: die *reine* Reconcile-Logik (`apply_reconcile`) ist IO-frei und damit
unit-testbar; `reconcile_channel`/`reconcile_all` umhuellen sie mit dem
YouTube-Client (pro-Channel-OAuth, exakt wie publish/bot) und der DB-Session.
Fail-soft: jeder API-/Parse-Fehler pro Kanal wird gefangen, der Rest laeuft weiter.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from sqlmodel import select

from backend.db import get_session
from backend.models import Channel, State, VideoItem, VideoStat, VideoStatSnapshot

# YouTube-URL-Formen -> 11-stellige Video-ID:
#   youtube.com/shorts/<id>, youtu.be/<id>, watch?v=<id>, /embed/<id>, /v/<id>
_ID_RE = re.compile(r"(?:shorts/|youtu\.be/|watch\?v=|embed/|/v/)([A-Za-z0-9_-]{11})")
# Nur diese States werden bei YT-Loeschung auf EXPIRED gezogen (idea/failed o.ae.
# haetten gar keine URL, also nie anfassen).
_LIVE_OR_SCHEDULED = {State.SCHEDULED, State.PUBLISHED}


def extract_video_id(url: str) -> Optional[str]:
    """YouTube-Video-ID aus einer URL (oder None). 11 Zeichen, URL-safe base64.
    Akzeptiert auch eine blanke ID."""
    if not url:
        return None
    m = _ID_RE.search(url)
    if m:
        return m.group(1)
    s = url.strip()
    return s if re.fullmatch(r"[A-Za-z0-9_-]{11}", s) else None


def video_id_of(item: VideoItem) -> Optional[str]:
    """Bekannte YT-ID eines Items: denormalisierte Spalte oder aus published_json."""
    if item.youtube_video_id:
        return item.youtube_video_id
    try:
        url = json.loads(item.published_json or "{}").get("youtube", "")
    except (ValueError, TypeError):
        return None
    return extract_video_id(str(url))


def apply_reconcile(items: Iterable[VideoItem], statuses: dict) -> dict:
    """Reine Reconcile-Regeln (kein IO) — mutiert die `items` in place.

    statuses: video_id -> YT-status-dict (privacyStatus, publishAt). FEHLT ein
    bekanntes Item in `statuses`, gilt es als auf YouTube nicht mehr vorhanden
    (geloescht). Nur Items mit ermittelbarer video_id werden betrachtet.
    Rueckgabe: Zaehler {checked, published, deleted} (published/deleted = *neue* Uebergaenge).
    """
    checked = published = deleted = 0
    for it in items:
        vid = video_id_of(it)
        if not vid:
            continue
        it.youtube_video_id = vid
        checked += 1
        st = statuses.get(vid)
        if st is None:
            # nicht (mehr) auf YouTube -> geloescht; Zeile behalten, State -> EXPIRED.
            if it.youtube_state != "deleted":
                it.youtube_state = "deleted"
                if it.state in _LIVE_OR_SCHEDULED:
                    it.state = State.EXPIRED
                it.updated_at = _now()
                deleted += 1
            continue
        privacy = st.get("privacyStatus") or ""
        it.youtube_state = privacy
        pa = _parse_dt(st.get("publishAt"))
        if pa is not None:
            it.publish_at = pa
        # scheduled + jetzt public => YouTube hat geflippt -> PUBLISHED.
        if privacy == "public" and it.state == State.SCHEDULED:
            it.state = State.PUBLISHED
            it.updated_at = _now()
            published += 1
    return {"checked": checked, "published": published, "deleted": deleted}


def fetch_statuses(yt, video_ids: Iterable[str]) -> dict:
    """videos.list(part=status) gebatcht (<=50 IDs/Call). video_id -> status-dict.
    Geloeschte IDs tauchen in der Antwort nicht auf -> fehlen im Ergebnis."""
    out: dict[str, dict] = {}
    for batch in _chunks(list(video_ids), 50):
        resp = yt.videos().list(part="status", id=",".join(batch)).execute()
        for v in resp.get("items", []):
            out[v["id"]] = v.get("status", {})
    return out


def reconcile_channel(channel_id: int) -> dict:
    """Einen Kanal gegen YouTube abgleichen (DB-Schreibzugriff). Pro-Channel-OAuth
    wie publish/bot. Nimmt die channel_id und holt den Kanal in der eigenen Session
    (kein detached/expired-Risiko). Rueckgabe: Reconcile-Zaehler + Kanal-Label."""
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if ch is None:
            return {"channel": f"ch{channel_id}", "error": "not found"}
        conf = ch.config()
        label = _label(ch)
        items = s.exec(select(VideoItem).where(VideoItem.channel_id == channel_id)).all()
        ids = [vid for vid in (video_id_of(it) for it in items) if vid]
        if not ids:
            return {"channel": label, "checked": 0, "published": 0, "deleted": 0}
        from backend.publishers import youtube as ytmod
        yt = ytmod._client(conf.get("youtube_token_path") or None,
                           conf.get("youtube_client_secret_path") or None)
        statuses = fetch_statuses(yt, ids)
        res = apply_reconcile(items, statuses)
        s.commit()
    res["channel"] = label
    return res


def reconcile_all() -> list[dict]:
    """Alle Kanaele abgleichen, fail-soft pro Kanal (ein Token-/Quota-Fehler bricht
    nicht den ganzen Lauf)."""
    out = []
    for cid in _channel_ids():
        try:
            out.append(reconcile_channel(cid))
        except Exception as e:  # noqa: BLE001 - fail-soft: Kanal-Fehler isolieren
            out.append({"channel": f"ch{cid}", "error": str(e)})
    return out


# ---------- P2: Lifetime-Stats (Data API statistics, ~real-time, billig) ----------

def fetch_statistics(yt, video_ids: Iterable[str]) -> dict:
    """videos.list(part=statistics) gebatcht (<=50/Call). video_id -> {views,likes,comments}."""
    out: dict[str, dict] = {}
    for batch in _chunks(list(video_ids), 50):
        resp = yt.videos().list(part="statistics", id=",".join(batch)).execute()
        for v in resp.get("items", []):
            st = v.get("statistics", {})
            out[v["id"]] = {"views": _int(st.get("viewCount")),
                            "likes": _int(st.get("likeCount")),
                            "comments": _int(st.get("commentCount"))}
    return out


def upsert_stats(session, item: VideoItem, data: dict, *, snapshot: bool = True) -> VideoStat:
    """VideoStat upsert (1 Zeile/Video) + optionaler Tages-Snapshot (max 1/Tag/Video)."""
    vs = session.get(VideoStat, item.id) or VideoStat(video_id=item.id)
    vs.youtube_video_id = item.youtube_video_id or video_id_of(item) or ""
    for key in ("views", "likes", "comments"):
        if key in data:
            setattr(vs, key, data[key])
    vs.fetched_at = _now()
    session.add(vs)
    if snapshot:
        _upsert_daily_snapshot(session, item.id, vs)
    return vs


def _upsert_daily_snapshot(session, video_id: int, vs: VideoStat) -> None:
    """Hoechstens ein Snapshot pro Kalendertag (UTC): existiert heute schon einer,
    wird er aktualisiert statt ein neuer angelegt."""
    last = session.exec(
        select(VideoStatSnapshot)
        .where(VideoStatSnapshot.video_id == video_id)
        .order_by(VideoStatSnapshot.ts.desc())
    ).first()
    if last is not None and last.ts.date() == _now().date():
        last.views, last.likes, last.comments = vs.views, vs.likes, vs.comments
        last.ts = _now()
        session.add(last)
    else:
        session.add(VideoStatSnapshot(video_id=video_id, views=vs.views,
                                      likes=vs.likes, comments=vs.comments))


def collect_stats_channel(channel_id: int) -> dict:
    """Lifetime-Stats fuer alle nicht-geloeschten Videos eines Kanals holen + upserten."""
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if ch is None:
            return {"channel": f"ch{channel_id}", "error": "not found"}
        conf = ch.config()
        label = _label(ch)
        items = s.exec(select(VideoItem).where(VideoItem.channel_id == channel_id)).all()
        idmap = {vid: it for it in items
                 if (vid := video_id_of(it)) and it.youtube_state != "deleted"}
        if not idmap:
            return {"channel": label, "updated": 0}
        from backend.publishers import youtube as ytmod
        yt = ytmod._client(conf.get("youtube_token_path") or None,
                           conf.get("youtube_client_secret_path") or None)
        stats = fetch_statistics(yt, list(idmap))
        for vid, data in stats.items():
            it = idmap.get(vid)
            if it is not None:
                upsert_stats(s, it, data)
        s.commit()
    return {"channel": label, "updated": len(stats)}


def collect_stats_all() -> list[dict]:
    """Lifetime-Stats aller Kanaele, fail-soft pro Kanal."""
    out = []
    for cid in _channel_ids():
        try:
            out.append(collect_stats_channel(cid))
        except Exception as e:  # noqa: BLE001
            out.append({"channel": f"ch{cid}", "error": str(e)})
    return out


# ---------- P3: Analytics-API (Retention/CTR/Impressions/Subs, ~48h Lag) ----------

# Zwei Metric-Gruppen getrennt abfragen: Impressions/CTR sind nicht immer mit den
# Core-Metriken kombinierbar -> jede Gruppe fail-soft, Ergebnis gemerged.
_ANALYTICS_CORE = ("views,estimatedMinutesWatched,averageViewPercentage,"
                   "averageViewDuration,subscribersGained")
_ANALYTICS_IMPRESSIONS = "impressions,impressionClickThroughRate"


def parse_analytics_report(resp: dict) -> dict:
    """reports.query-Antwort (columnHeaders + rows, dimension 'video') -> {video_id: {metric: value}}."""
    headers = [h.get("name") for h in resp.get("columnHeaders", [])]
    if "video" not in headers:
        return {}
    vi = headers.index("video")
    out: dict[str, dict] = {}
    for row in resp.get("rows") or []:
        out[row[vi]] = {headers[i]: row[i] for i in range(len(headers)) if i != vi}
    return out


def _ya_query(ya, video_ids, metrics, start, end) -> dict:
    """Ein reports.query-Call (dimension=video). Fail-soft -> {} bei Lag/Quota/Inkompatibilitaet."""
    try:
        resp = ya.reports().query(
            ids="channel==MINE", startDate=start, endDate=end,
            metrics=metrics, dimensions="video",
            filters="video==" + ",".join(video_ids), maxResults=500,
        ).execute()
        return parse_analytics_report(resp)
    except Exception:  # noqa: BLE001 - Analytics darf den Poll nie brechen
        return {}


def fetch_video_analytics(ya, video_ids: Iterable[str], start: str, end: str) -> dict:
    """Aggregierte Per-Video-Analytics ueber [start,end] (Merge Core- + Impressions-Call)."""
    ids = list(video_ids)
    if not ids:
        return {}
    merged: dict[str, dict] = {}
    for metrics in (_ANALYTICS_CORE, _ANALYTICS_IMPRESSIONS):
        for vid, m in _ya_query(ya, ids, metrics, start, end).items():
            merged.setdefault(vid, {}).update(m)
    return merged


def apply_analytics(vs: VideoStat, m: dict) -> None:
    """Analytics-Metriken (Strings/Zahlen) None-safe auf einen VideoStat mappen."""
    vs.estimated_minutes_watched = _num(m.get("estimatedMinutesWatched"), vs.estimated_minutes_watched)
    vs.avg_view_pct = _num(m.get("averageViewPercentage"), vs.avg_view_pct)
    vs.avg_view_seconds = _num(m.get("averageViewDuration"), vs.avg_view_seconds)
    vs.subscribers_gained = _intn(m.get("subscribersGained"), vs.subscribers_gained)
    vs.impressions = _intn(m.get("impressions"), vs.impressions)
    vs.ctr = _num(m.get("impressionClickThroughRate"), vs.ctr)
    vs.analytics_at = _now()


def collect_analytics_channel(channel_id: int, *, days: int = 28) -> dict:
    """Per-Video-Analytics (letzte `days` Tage) holen + auf VideoStat upserten."""
    end = _now().date()
    start = end - timedelta(days=days)
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if ch is None:
            return {"channel": f"ch{channel_id}", "error": "not found"}
        conf = ch.config()
        label = _label(ch)
        items = s.exec(select(VideoItem).where(VideoItem.channel_id == channel_id)).all()
        idmap = {vid: it for it in items
                 if (vid := video_id_of(it)) and it.youtube_state != "deleted"}
        if not idmap:
            return {"channel": label, "updated": 0}
        from backend.publishers import youtube as ytmod
        ya = ytmod._analytics_client(conf.get("youtube_token_path") or None,
                                     conf.get("youtube_client_secret_path") or None)
        data = fetch_video_analytics(ya, list(idmap), start.isoformat(), end.isoformat())
        n = 0
        for vid, m in data.items():
            it = idmap.get(vid)
            if it is None:
                continue
            vs = s.get(VideoStat, it.id) or VideoStat(video_id=it.id, youtube_video_id=vid)
            apply_analytics(vs, m)
            s.add(vs)
            n += 1
        s.commit()
    return {"channel": label, "updated": n}


def collect_analytics_all() -> list[dict]:
    """Analytics aller Kanaele, fail-soft pro Kanal."""
    out = []
    for cid in _channel_ids():
        try:
            out.append(collect_analytics_channel(cid))
        except Exception as e:  # noqa: BLE001
            out.append({"channel": f"ch{cid}", "error": str(e)})
    return out


# ---------- intern ----------

def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _num(v, default=None):
    """float(v) oder default (fuer None-bare Analytics-Felder)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _intn(v, default=None):
    """int(v) oder default (nullable)."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(s) -> Optional[datetime]:
    """ISO-8601 (auch mit 'Z') -> tz-aware datetime, sonst None."""
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _label(ch: Channel) -> str:
    return ch.slug or ch.name or f"ch{ch.id}"


def _channel_ids() -> list[int]:
    with get_session() as s:
        return [c.id for c in s.exec(select(Channel)).all()]

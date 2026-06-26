from datetime import datetime, timedelta, timezone

from sqlmodel import select

from backend.db import get_session, init_db
from backend.models import Channel, State, VideoItem, VideoStat, VideoStatSnapshot
from backend import youtube_sync as ys

VID = "abcDEF123_-"


class _FakeReq:
    def __init__(self, payload): self._p = payload
    def execute(self): return self._p


class _FakeVideos:
    def __init__(self, payload): self._p = payload
    def list(self, part, id): return _FakeReq(self._p)


class _FakeYT:
    def __init__(self, payload): self._p = payload
    def videos(self): return _FakeVideos(self._p)


def test_fetch_statistics_parses_counts():
    payload = {"items": [{"id": VID, "statistics":
                          {"viewCount": "1234", "likeCount": "56", "commentCount": "7"}}]}
    out = ys.fetch_statistics(_FakeYT(payload), [VID])
    assert out[VID] == {"views": 1234, "likes": 56, "comments": 7}


def test_fetch_statistics_missing_counts_default_zero():
    payload = {"items": [{"id": VID, "statistics": {}}]}  # z.B. likes verborgen
    assert ys.fetch_statistics(_FakeYT(payload), [VID])[VID] == {"views": 0, "likes": 0, "comments": 0}


def _make_item(s, **kw) -> VideoItem:
    ch = Channel(name="t"); s.add(ch); s.commit(); s.refresh(ch)
    it = VideoItem(channel_id=ch.id, **kw); s.add(it); s.commit(); s.refresh(it)
    return it


def test_upsert_stats_creates_row_and_snapshot(tmp_path):
    init_db(tmp_path / "stats.db")
    with get_session() as s:
        it = _make_item(s, youtube_video_id=VID, state=State.PUBLISHED)
        ys.upsert_stats(s, it, {"views": 100, "likes": 5, "comments": 1})
        s.commit()
        vs = s.get(VideoStat, it.id)
        assert (vs.views, vs.likes, vs.comments, vs.youtube_video_id) == (100, 5, 1, VID)
        snaps = s.exec(select(VideoStatSnapshot).where(VideoStatSnapshot.video_id == it.id)).all()
        assert len(snaps) == 1 and snaps[0].views == 100


def test_upsert_stats_same_day_updates_single_snapshot(tmp_path):
    init_db(tmp_path / "stats2.db")
    with get_session() as s:
        it = _make_item(s, youtube_video_id=VID, state=State.PUBLISHED)
        ys.upsert_stats(s, it, {"views": 100})
        ys.upsert_stats(s, it, {"views": 150})
        s.commit()
        snaps = s.exec(select(VideoStatSnapshot).where(VideoStatSnapshot.video_id == it.id)).all()
        assert len(snaps) == 1 and snaps[0].views == 150
        assert s.get(VideoStat, it.id).views == 150


def test_upsert_stats_new_day_adds_snapshot(tmp_path):
    init_db(tmp_path / "stats3.db")
    with get_session() as s:
        it = _make_item(s, youtube_video_id=VID, state=State.PUBLISHED)
        s.add(VideoStatSnapshot(video_id=it.id, views=50,
                                ts=datetime.now(timezone.utc) - timedelta(days=1)))
        s.commit()
        ys.upsert_stats(s, it, {"views": 120})
        s.commit()
        snaps = s.exec(select(VideoStatSnapshot).where(VideoStatSnapshot.video_id == it.id)).all()
        assert len(snaps) == 2
        assert sorted(x.views for x in snaps) == [50, 120]

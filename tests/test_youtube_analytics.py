from backend import youtube_sync as ys
from backend.db import get_session, init_db
from backend.models import Channel, State, VideoItem, VideoStat

VID = "abcDEF123_-"


class _FakeReq:
    def __init__(self, payload): self._p = payload
    def execute(self): return self._p


class _FakeReports:
    def __init__(self, holder): self.holder = holder
    def query(self, **kw):
        self.holder.setdefault("calls", []).append(kw["metrics"])
        if "impressions" in kw["metrics"]:
            payload = {"columnHeaders": [{"name": "video"}, {"name": "impressions"},
                                         {"name": "impressionClickThroughRate"}],
                       "rows": [[VID, 1000, 4.5]]}
        else:
            payload = {"columnHeaders": [{"name": "video"}, {"name": "views"},
                                         {"name": "averageViewPercentage"},
                                         {"name": "averageViewDuration"},
                                         {"name": "subscribersGained"},
                                         {"name": "estimatedMinutesWatched"}],
                       "rows": [[VID, 1234, 45.3, 12.7, 8, 260.5]]}
        return _FakeReq(payload)


class _FakeYA:
    def __init__(self): self.holder = {}
    def reports(self): return _FakeReports(self.holder)


def test_parse_analytics_report_maps_rows():
    resp = {"columnHeaders": [{"name": "video"}, {"name": "views"}, {"name": "averageViewPercentage"}],
            "rows": [[VID, 1234, 45.3]]}
    out = ys.parse_analytics_report(resp)
    assert out[VID] == {"views": 1234, "averageViewPercentage": 45.3}


def test_parse_analytics_report_no_video_dim_returns_empty():
    assert ys.parse_analytics_report({"columnHeaders": [{"name": "day"}], "rows": [["2026-06-01"]]}) == {}
    assert ys.parse_analytics_report({}) == {}


def test_fetch_video_analytics_merges_core_and_impressions():
    merged = ys.fetch_video_analytics(_FakeYA(), [VID], "2026-06-01", "2026-06-28")
    m = merged[VID]
    assert m["views"] == 1234 and m["averageViewPercentage"] == 45.3
    assert m["impressions"] == 1000 and m["impressionClickThroughRate"] == 4.5


def test_apply_analytics_maps_and_parses_strings():
    vs = VideoStat(video_id=1)
    ys.apply_analytics(vs, {"averageViewPercentage": "45.3", "averageViewDuration": "12.7",
                            "subscribersGained": "8", "impressions": "1000",
                            "impressionClickThroughRate": "4.5", "estimatedMinutesWatched": "260.5"})
    assert vs.avg_view_pct == 45.3
    assert vs.avg_view_seconds == 12.7
    assert vs.subscribers_gained == 8
    assert vs.impressions == 1000
    assert vs.ctr == 4.5
    assert vs.analytics_at is not None


def test_collect_analytics_channel_writes_videostat(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.settings.load_settings",
                        lambda: {"brand": {}, "asset_priority": []})
    from backend.publishers import youtube as ytmod
    monkeypatch.setattr(ytmod, "_analytics_client", lambda *a, **k: _FakeYA())
    init_db(tmp_path / "an.db")
    with get_session() as s:
        ch = Channel(name="t"); s.add(ch); s.commit(); s.refresh(ch)
        it = VideoItem(channel_id=ch.id, state=State.PUBLISHED, youtube_video_id=VID)
        s.add(it); s.commit(); s.refresh(it)
        ch_id, it_id = ch.id, it.id
    res = ys.collect_analytics_channel(ch_id)
    assert res["updated"] == 1
    with get_session() as s:
        vs = s.get(VideoStat, it_id)
        assert vs is not None
        assert vs.avg_view_pct == 45.3 and vs.ctr == 4.5 and vs.subscribers_gained == 8
        assert vs.impressions == 1000

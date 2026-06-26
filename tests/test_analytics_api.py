import json

import pytest
from fastapi.testclient import TestClient

from backend import db, main
from backend.db import get_session
from backend.models import Channel, State, VideoItem, VideoStat, VideoStatSnapshot

LIVE_VID = "aaaaaaaaaaa"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOSHORTS_NO_WORKER", "1")
    monkeypatch.setenv("AUTOSHORTS_NO_SCHEDULER", "1")
    monkeypatch.setattr(main.cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main.cfg, "SETTINGS_FILE", tmp_path / "settings.json")
    db.init_db(tmp_path / "an.db")
    return TestClient(main.app)


def _seed():
    with get_session() as s:
        ch = Channel(name="ocean", slug="ocean")
        s.add(ch); s.commit(); s.refresh(ch)
        live = VideoItem(channel_id=ch.id, topic="A", state=State.PUBLISHED,
                         youtube_state="public", youtube_video_id=LIVE_VID,
                         published_json=json.dumps({"youtube": f"https://youtube.com/shorts/{LIVE_VID}"}))
        sched = VideoItem(channel_id=ch.id, topic="B", state=State.SCHEDULED,
                          youtube_video_id="bbbbbbbbbbb")
        s.add(live); s.add(sched); s.commit(); s.refresh(live)
        s.add(VideoStat(video_id=live.id, youtube_video_id=LIVE_VID, views=1000, likes=50,
                        comments=5, avg_view_pct=45.0, ctr=4.0, subscribers_gained=8))
        s.add(VideoStatSnapshot(video_id=live.id, views=1000))
        s.commit()
        return ch.id, live.id


def test_analytics_overview_aggregates(client):
    _seed()
    d = client.get("/api/analytics/overview").json()
    assert d["totals"]["views"] == 1000
    assert d["totals"]["subs"] == 8
    assert d["totals"]["live"] == 1 and d["totals"]["scheduled"] == 1
    ch = d["channels"][0]
    assert ch["online"] == 1 and ch["scheduled"] == 1
    assert ch["avg_retention"] == 45.0 and ch["avg_ctr"] == 4.0
    assert any(v["topic"] == "A" and v["views"] == 1000 for v in d["videos"])


def test_analytics_video_detail(client):
    _, lid = _seed()
    d = client.get(f"/api/analytics/video/{lid}").json()
    assert d["views"] == 1000 and d["retention"] == 45.0
    assert d["url"].endswith(LIVE_VID)
    assert len(d["series"]) >= 1
    assert client.get("/api/analytics/video/99999").status_code == 404


def test_overview_exposes_reconciled_youtube_counts(client):
    _seed()
    row = client.get("/api/overview").json()[0]
    assert row["youtube"]["online"] == 1
    assert row["youtube"]["scheduled"] == 1
    assert row["youtube"]["deleted"] == 0

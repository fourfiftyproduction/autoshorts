from datetime import datetime, timezone

import backend.publishers.youtube as yt


class _FakeReq:
    def next_chunk(self):
        return None, {"id": "VID123"}


class _FakeVideos:
    def __init__(self, captured):
        self.captured = captured

    def insert(self, part, body, media_body):
        self.captured["part"] = part
        self.captured["body"] = body
        return _FakeReq()


class _FakeYT:
    def __init__(self, captured):
        self._v = _FakeVideos(captured)

    def videos(self):
        return self._v


def _patch(monkeypatch, captured):
    monkeypatch.setattr(yt, "_credentials", lambda **k: object())
    import googleapiclient.discovery as disc
    import googleapiclient.http as http
    monkeypatch.setattr(disc, "build", lambda *a, **k: _FakeYT(captured))
    monkeypatch.setattr(http, "MediaFileUpload", lambda *a, **k: object())


def test_publish_at_sets_field_and_forces_private(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    pa = datetime(2026, 6, 15, 22, 0, tzinfo=timezone.utc)
    url = yt.upload("v.mp4", "Title", "Desc", ["a"], privacy_status="public", publish_at=pa)
    assert url == "https://youtube.com/shorts/VID123"
    status = captured["body"]["status"]
    assert status["privacyStatus"] == "private"          # erzwungen trotz public
    assert status["publishAt"] == "2026-06-15T22:00:00+00:00"
    assert status["selfDeclaredMadeForKids"] is False


def test_no_publish_at_keeps_privacy(monkeypatch):
    captured = {}
    _patch(monkeypatch, captured)
    yt.upload("v.mp4", "T", "D", ["a"], privacy_status="public")
    status = captured["body"]["status"]
    assert status["privacyStatus"] == "public"
    assert "publishAt" not in status

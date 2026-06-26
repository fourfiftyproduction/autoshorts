import json
import time

from backend import scheduler


def _patch_collectors(monkeypatch):
    calls = []
    monkeypatch.setattr("backend.youtube_sync.reconcile_all", lambda: calls.append("rec"))
    monkeypatch.setattr("backend.youtube_sync.collect_stats_all", lambda: calls.append("stat"))
    monkeypatch.setattr("backend.youtube_sync.collect_analytics_all", lambda: calls.append("an"))
    return calls


async def test_poll_runs_all_when_due(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "st.json")
    calls = _patch_collectors(monkeypatch)
    await scheduler._poll_youtube({"youtube_poll_enabled": True})
    assert set(calls) == {"rec", "stat", "an"}
    st = json.loads((tmp_path / "st.json").read_text())
    assert "last_reconcile_ts" in st and "last_analytics_ts" in st


async def test_poll_skips_when_recent(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "st.json")
    (tmp_path / "st.json").write_text(json.dumps(
        {"last_reconcile_ts": time.time(), "last_analytics_ts": time.time()}))
    calls = _patch_collectors(monkeypatch)
    await scheduler._poll_youtube({"youtube_poll_enabled": True})
    assert calls == []


async def test_poll_reconcile_due_but_analytics_recent(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "st.json")
    # reconcile vor 2h (faellig), analytics gerade eben (nicht faellig)
    (tmp_path / "st.json").write_text(json.dumps(
        {"last_reconcile_ts": time.time() - 7200, "last_analytics_ts": time.time()}))
    calls = _patch_collectors(monkeypatch)
    await scheduler._poll_youtube({"youtube_poll_enabled": True})
    assert "rec" in calls and "stat" in calls and "an" not in calls


async def test_poll_respects_disable_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "st.json")
    calls = _patch_collectors(monkeypatch)
    await scheduler._poll_youtube({"youtube_poll_enabled": False})
    assert calls == []


async def test_poll_failsoft_on_collector_error(tmp_path, monkeypatch):
    monkeypatch.setattr(scheduler, "_STATE_FILE", tmp_path / "st.json")

    def boom():
        raise RuntimeError("token missing")
    monkeypatch.setattr("backend.youtube_sync.reconcile_all", boom)
    monkeypatch.setattr("backend.youtube_sync.collect_stats_all", lambda: None)
    monkeypatch.setattr("backend.youtube_sync.collect_analytics_all", lambda: None)
    # darf nicht werfen, und der Timestamp wird trotzdem gesetzt (kein Retry-Sturm)
    await scheduler._poll_youtube({"youtube_poll_enabled": True})
    st = json.loads((tmp_path / "st.json").read_text())
    assert "last_reconcile_ts" in st

import pytest
from fastapi.testclient import TestClient

from backend import db, main
from backend.models import State


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOSHORTS_NO_WORKER", "1")
    monkeypatch.setattr(main.cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main.cfg, "SETTINGS_FILE", tmp_path / "settings.json")
    db.init_db(tmp_path / "api.db")
    return TestClient(main.app)


def _mk(client, topic="T"):
    ch = client.post("/api/channels", json={"name": "c1"}).json()
    return client.post("/api/items", json={"channel_id": ch["id"], "topic": topic}).json()


def test_create_and_list_items(client):
    item = _mk(client)
    assert item["state"] == State.IDEA
    assert len(client.get("/api/items").json()) == 1


def test_delete_item_removes_it(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main.cfg, "STORAGE_DIR", tmp_path / "storage")
    item = _mk(client)
    item_dir = tmp_path / "storage" / str(item["id"])
    item_dir.mkdir(parents=True)
    (item_dir / "final.mp4").write_bytes(b"x")
    r = client.delete(f"/api/items/{item['id']}")
    assert r.status_code == 200 and r.json()["deleted"] == item["id"]
    assert len(client.get("/api/items").json()) == 0
    assert not item_dir.exists()  # Storage-Verzeichnis mitgeloescht


def test_delete_unknown_item_404(client):
    assert client.delete("/api/items/9999").status_code == 404


def test_approve_flow(client):
    item = _mk(client)
    client.patch(f"/api/items/{item['id']}", json={"state": State.SCRIPT_REVIEW})
    r = client.post(f"/api/items/{item['id']}/approve")
    assert r.json()["state"] == State.RENDERING


def test_approve_skips_disabled_next_gate(client):
    s = client.get("/api/settings").json()
    s["gates"]["publish_approval"] = False
    client.put("/api/settings", json=s)
    item = _mk(client)
    client.patch(f"/api/items/{item['id']}", json={"state": State.VIDEO_REVIEW})
    r = client.post(f"/api/items/{item['id']}/approve")
    assert r.json()["state"] == State.PUBLISHING


def test_reject_sets_failed_with_message(client):
    item = _mk(client)
    client.patch(f"/api/items/{item['id']}", json={"state": State.VIDEO_REVIEW})
    r = client.post(f"/api/items/{item['id']}/reject", json={"reason": "bad hook"})
    assert r.json()["state"] == State.FAILED
    assert r.json()["error_message"] == "bad hook"


def test_retry_restores_prev_state(client):
    item = _mk(client)
    client.patch(f"/api/items/{item['id']}",
                 json={"state": State.FAILED, "prev_state": State.RENDERING})
    r = client.post(f"/api/items/{item['id']}/retry")
    assert r.json()["state"] == State.RENDERING


def test_media_no_video_path_returns_404(client):
    item = _mk(client)
    r = client.get(f"/media/{item['id']}")
    assert r.status_code == 404


def test_approve_video_review_pregen_publish_meta(client, monkeypatch):
    import backend.pipeline.publishmeta as pm
    fake_meta = {
        "youtube": {"title": "T", "caption": "d", "hashtags": ["#shorts"]},
        "tiktok": {"title": "", "caption": "c", "hashtags": ["#fyp"]},
        "instagram": {"title": "", "caption": "c", "hashtags": ["#reels"]},
    }
    monkeypatch.setattr(pm, "generate", lambda topic, script, music_credit="", asset_credits="": fake_meta)
    item = _mk(client)
    client.patch(f"/api/items/{item['id']}", json={"state": State.VIDEO_REVIEW})
    r = client.post(f"/api/items/{item['id']}/approve")
    assert r.status_code == 200
    import json
    meta = json.loads(r.json()["publish_meta_json"])
    assert meta["youtube"]["title"] == "T"

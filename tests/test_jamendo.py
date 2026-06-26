import json
from pathlib import Path

import httpx

from backend.editing import jamendo


def _resp(results):
    return httpx.Response(200, json={"headers": {"status": "success"}, "results": results})


def test_cc_by_filter_accepts_plain_by_only():
    assert jamendo._is_cc_by("http://creativecommons.org/licenses/by/3.0/")
    assert not jamendo._is_cc_by("http://creativecommons.org/licenses/by-nc/3.0/")
    assert not jamendo._is_cc_by("http://creativecommons.org/licenses/by-nd/4.0/")
    assert not jamendo._is_cc_by("http://creativecommons.org/licenses/by-sa/3.0/")


def test_fetch_picks_first_cc_by_hit_and_writes_file(tmp_path, monkeypatch):
    monkeypatch.setattr(jamendo, "CACHE_DIR", tmp_path / "cache")
    results = [
        {"id": 1, "name": "NC Track", "artist_name": "A",
         "license_ccurl": "http://creativecommons.org/licenses/by-nc/3.0/",
         "audiodownload": "http://x/nc.mp3", "audiodownload_allowed": True},
        {"id": 2, "name": "Good Track", "artist_name": "B",
         "license_ccurl": "http://creativecommons.org/licenses/by/3.0/",
         "audiodownload": "http://x/ok.mp3", "audiodownload_allowed": True},
    ]
    calls = {}

    def fake_get(url, **kw):
        if "tracks" in url:
            calls["search"] = kw["params"]
            return _resp(results)
        return httpx.Response(200, content=b"M" * 5000)  # mp3 body

    monkeypatch.setattr(jamendo.httpx, "get", fake_get)
    dest = tmp_path / "epic.mp3"
    credit = jamendo.fetch("epic cinematic", dest, key="K")
    assert credit == {"track": "Good Track", "artist": "B", "license": "CC BY"}
    assert dest.exists() and dest.stat().st_size > 1000
    assert calls["search"]["vocalinstrumental"] == "instrumental"


def test_fetch_returns_none_without_key(tmp_path, monkeypatch):
    monkeypatch.setattr(jamendo, "api_key", lambda: "")
    assert jamendo.fetch("epic", tmp_path / "x.mp3") is None


def test_fetch_uses_cache_on_second_call(tmp_path, monkeypatch):
    monkeypatch.setattr(jamendo, "CACHE_DIR", tmp_path / "cache")
    n = {"search": 0}

    def fake_get(url, **kw):
        if "tracks" in url:
            n["search"] += 1
            return _resp([{"id": 2, "name": "T", "artist_name": "B",
                           "license_ccurl": "http://creativecommons.org/licenses/by/3.0/",
                           "audiodownload": "http://x/ok.mp3", "audiodownload_allowed": True}])
        return httpx.Response(200, content=b"M" * 5000)

    monkeypatch.setattr(jamendo.httpx, "get", fake_get)
    d1 = tmp_path / "a.mp3"; d2 = tmp_path / "b.mp3"
    c1 = jamendo.fetch("epic", d1, key="K")
    c2 = jamendo.fetch("epic", d2, key="K")
    assert c1 == c2 and n["search"] == 1 and d2.exists()

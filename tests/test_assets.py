import pytest

from backend.pipeline import assets


def test_router_falls_back_in_priority_order(monkeypatch, tmp_path):
    calls = []
    def fail(name):
        def f(shot, out_dir, seconds, style=""):
            calls.append(name)
            raise assets.SourceUnavailable(name)
        return f
    def ok(shot, out_dir, seconds, style=""):
        calls.append("pexels")
        p = tmp_path / "clip.mp4"; p.write_bytes(b"x"); return str(p)
    monkeypatch.setitem(assets.SOURCES, "modelscope", fail("modelscope"))
    monkeypatch.setitem(assets.SOURCES, "pollinations", fail("pollinations"))
    monkeypatch.setitem(assets.SOURCES, "pexels", ok)
    path = assets.fetch_clip("a cat", str(tmp_path), 5,
                             priority=["modelscope", "pollinations", "pexels"])
    assert calls == ["modelscope", "pollinations", "pexels"] and path.endswith("clip.mp4")


def test_all_fail_raises(monkeypatch, tmp_path):
    def f(shot, out_dir, seconds, style=""): raise assets.SourceUnavailable("x")
    monkeypatch.setitem(assets.SOURCES, "pexels", f)
    with pytest.raises(assets.AllSourcesFailed):
        assets.fetch_clip("a cat", str(tmp_path), 5, priority=["pexels"])


def test_unexpected_source_errors_do_not_have_to_be_caught_but_sourceunavailable_chain_works(monkeypatch, tmp_path):
    # FileNotFoundError wrapped as SourceUnavailable inside source fns is the contract;
    # router itself only catches SourceUnavailable. Verify chain continues on SourceUnavailable
    # raised from a wrapped low-level error.
    def wrapped_fail(shot, out_dir, seconds, style=""):
        try:
            raise FileNotFoundError("ffmpeg missing")
        except FileNotFoundError as e:
            raise assets.SourceUnavailable(f"pollinations: {e}") from e
    def ok(shot, out_dir, seconds, style=""):
        p = tmp_path / "c.mp4"; p.write_bytes(b"x"); return str(p)
    monkeypatch.setitem(assets.SOURCES, "pollinations", wrapped_fail)
    monkeypatch.setitem(assets.SOURCES, "pexels", ok)
    path = assets.fetch_clip("x", str(tmp_path), 5, priority=["pollinations", "pexels"])
    assert path.endswith("c.mp4")


def test_sources_registered():
    assert set(assets.SOURCES) == {"nasa", "wikimedia", "cloudflare", "pollinations",
                                   "alibaba_image", "pexels", "pixabay", "coverr"}


def test_pixabay_and_coverr_without_key_raise(monkeypatch):
    monkeypatch.setattr(assets.cfg, "load_settings",
                        lambda: {"pixabay_api_key": "", "coverr_api_key": ""})
    with pytest.raises(assets.SourceUnavailable):
        assets._pixabay("a cat", ".", 5)
    with pytest.raises(assets.SourceUnavailable):
        assets._coverr("a cat", ".", 5)


def test_pixabay_picks_portrait_long_enough():
    hits = [
        {"duration": 2, "videos": {"large": {"url": "short.mp4", "width": 1920, "height": 1080}}},
        {"duration": 10, "videos": {"large": {"url": "land.mp4", "width": 1920, "height": 1080}}},
        {"duration": 10, "videos": {"large": {"url": "port.mp4", "width": 1080, "height": 1920},
                                     "medium": {"url": "port_m.mp4"}}},
    ]
    # portrait + lang genug bevorzugt -> port.mp4
    assert assets._pixabay_url(hits, 5) == "port.mp4"


def test_pixabay_parses_hit(monkeypatch, tmp_path):
    monkeypatch.setattr(assets.cfg, "load_settings", lambda: {"pixabay_api_key": "K"})
    class R:
        status_code = 200
        def json(self):
            return {"hits": [{"duration": 8,
                    "videos": {"large": {"url": "http://x/v.mp4", "width": 1080, "height": 1920}}}]}
    monkeypatch.setattr(assets.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(assets, "_download_mp4",
                        lambda url, out, tag: f"{tag}:{url}")
    assert assets._pixabay("shrimp", str(tmp_path), 5) == "pixabay:http://x/v.mp4"


def test_coverr_parses_hit(monkeypatch, tmp_path):
    monkeypatch.setattr(assets.cfg, "load_settings", lambda: {"coverr_api_key": "K"})
    class R:
        status_code = 200
        def json(self):
            return {"hits": [{"duration": 9,
                    "urls": {"mp4_download": "http://c/dl.mp4", "mp4": "http://c/v.mp4"}}]}
    monkeypatch.setattr(assets.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(assets, "_download_mp4", lambda url, out, tag: f"{tag}:{url}")
    # mp4_download bevorzugt
    assert assets._coverr("ocean", str(tmp_path), 5) == "coverr:http://c/dl.mp4"


def test_coverr_no_results_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(assets.cfg, "load_settings", lambda: {"coverr_api_key": "K"})
    class R:
        status_code = 200
        def json(self): return {"hits": []}
    monkeypatch.setattr(assets.httpx, "get", lambda *a, **k: R())
    with pytest.raises(assets.SourceUnavailable):
        assets._coverr("zzz", str(tmp_path), 5)


def test_cloudflare_without_creds_raises(monkeypatch):
    monkeypatch.setattr(assets.cfg, "load_settings",
                        lambda: {"cloudflare_account_id": "", "cloudflare_api_token": ""})
    with pytest.raises(assets.SourceUnavailable):
        assets._cloudflare("a cat", ".", 5)


def test_detect_planet_word_boundary():
    assert assets.detect_planet("the surface of Venus") == "venus"
    assert assets.detect_planet("a calm shot", "Saturn and its rings") == "saturn"
    assert assets.detect_planet("a marshal walks") is None   # 'mars' nicht in 'marshal'
    assert assets.detect_planet("just a nebula") is None


def test_flux_lock_pins_planet_and_negates_rings():
    venus = assets._planet_flux_lock("the planet Venus glowing")
    assert "Venus" in venus and "no planetary rings" in venus
    # Ring-Planet -> KEIN Ring-Negativ
    saturn = assets._planet_flux_lock("Saturn up close")
    assert "Saturn" in saturn and "no planetary rings" not in saturn
    assert assets._planet_flux_lock("a swirling nebula") == ""


def test_cloudflare_prompt_carries_planet_lock(monkeypatch, tmp_path):
    monkeypatch.setattr(assets.cfg, "load_settings",
                        lambda: {"cloudflare_account_id": "A", "cloudflare_api_token": "T"})
    seen = {}
    import base64 as _b64
    class R:
        status_code = 200
        text = "ok"
        def json(self):
            return {"result": {"image": _b64.b64encode(b"img").decode()}}
    def fake_post(url, headers=None, json=None, timeout=None):
        seen["prompt"] = json["prompt"]
        return R()
    monkeypatch.setattr(assets.httpx, "post", fake_post)
    monkeypatch.setattr(assets, "_ken_burns", lambda img, out, sec: f"kb:{img}")
    assets._cloudflare("the surface of Venus", str(tmp_path), 5)
    assert "Venus" in seen["prompt"] and "no planetary rings" in seen["prompt"]


def test_nasa_rejects_wrong_planet_then_falls_through(monkeypatch, tmp_path):
    # Venus-Query, NASA liefert NUR ein Saturn-Foto -> verworfen -> SourceUnavailable.
    def item(title):
        return {"href": "h", "data": [{"title": title}]}
    class R:
        status_code = 200
        def json(self):
            return {"collection": {"items": [item("Saturn and its rings")]}}
    monkeypatch.setattr(assets.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(assets, "_nasa_download_jpg", lambda it, out: "x.jpg")
    with pytest.raises(assets.SourceUnavailable):
        assets._nasa("Venus", str(tmp_path), 5)


def test_nasa_keeps_right_planet(monkeypatch, tmp_path):
    def item(title):
        return {"href": "h", "data": [{"title": title}]}
    class R:
        status_code = 200
        def json(self):
            return {"collection": {"items": [
                item("Saturn cassini"), item("Venus from Mariner 10")]}}
    monkeypatch.setattr(assets.httpx, "get", lambda *a, **k: R())
    grabbed = {}
    def fake_dl(it, out):
        grabbed["title"] = it["data"][0]["title"]
        return "venus.jpg"
    monkeypatch.setattr(assets, "_nasa_download_jpg", fake_dl)
    monkeypatch.setattr(assets, "_ken_burns", lambda img, out, sec: f"kb:{img}")
    assets._nasa("Venus", str(tmp_path), 5)
    assert "Venus" in grabbed["title"]   # nicht das Saturn-Foto


def test_get_ffmpeg_returns_existing_path():
    from backend.ffmpeg_util import get_ffmpeg
    import os
    assert os.path.exists(get_ffmpeg())


def test_kb_variant_covers_pan_and_zoomout():
    variants = {assets._kb_variant(i) for i in range(8)}
    joined = " ".join(variants)
    # mindestens eine Pan-Variante (x bewegt sich) und eine Zoom-out-Variante
    assert "on/" in joined            # zeit-/frame-abhängige Bewegung vorhanden
    assert len(variants) >= 2         # nicht alle identisch

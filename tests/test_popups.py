from backend.editing import popups


def test_normalize_word_strips_punct_and_case():
    assert popups.normalize_word("Saturn!") == "saturn"
    assert popups.normalize_word("  MIND-bender,") == "mindbender"


def test_match_time_finds_word_in_window():
    words = [("the", 0.0, 0.2), ("Saturn", 0.2, 0.7), ("rings", 0.7, 1.1)]
    t = popups.match_time("saturn", words, win_start=0.0, win_end=3.0)
    assert t == 0.2


def test_match_time_returns_none_when_absent_or_out_of_window():
    words = [("Saturn", 5.0, 5.5)]
    assert popups.match_time("saturn", words, win_start=0.0, win_end=3.0) is None
    assert popups.match_time("jupiter", words, win_start=0.0, win_end=10.0) is None


def test_sticker_card_makes_rgba_rounded(tmp_path):
    from PIL import Image
    src = tmp_path / "src.jpg"
    Image.new("RGB", (800, 600), (10, 120, 200)).save(src)
    out = tmp_path / "card.png"
    res = popups.sticker_card(str(src), str(out), width=300)
    assert res == str(out) and out.exists()
    im = Image.open(out)
    assert im.mode == "RGBA"
    assert im.width == 300
    # Ecke muss transparent sein (runde Ecke + Schatten-Rand)
    assert im.getpixel((0, 0))[3] == 0


def test_sticker_card_failsoft_on_missing(tmp_path):
    assert popups.sticker_card(str(tmp_path / "nope.jpg"), str(tmp_path / "o.png")) is None


def test_resolve_emoji_codepoint_and_cache(tmp_path, monkeypatch):
    calls = {"n": 0}
    def fake_get(url, **kw):
        calls["n"] += 1
        class R:
            status_code = 200
            # 1x1 transparent PNG
            content = bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
                "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082")
        return R()
    monkeypatch.setattr(popups.httpx, "get", fake_get)
    p1 = popups.resolve_emoji("🤯", str(tmp_path))
    assert p1 and p1.endswith("1f92f.png")
    p2 = popups.resolve_emoji("🤯", str(tmp_path))   # Cache-Hit
    assert p2 == p1 and calls["n"] == 1               # nur 1x geladen


def test_resolve_emoji_failsoft(tmp_path, monkeypatch):
    def boom(url, **kw):
        raise RuntimeError("net down")
    monkeypatch.setattr(popups.httpx, "get", boom)
    assert popups.resolve_emoji("🤯", str(tmp_path)) is None


def test_resolve_emoji_rejects_non_png_response(tmp_path, monkeypatch):
    """CDN returns 200 with HTML (e.g. error page) -> must return None, no cache file written."""
    def fake_get(url, **kw):
        class R:
            status_code = 200
            content = b"<html>not found</html>"
        return R()
    monkeypatch.setattr(popups.httpx, "get", fake_get)
    result = popups.resolve_emoji("🤯", str(tmp_path))
    assert result is None
    # Cache file must NOT be written
    dest = tmp_path / "1f92f.png"
    assert not dest.exists()


def test_render_popup_clip_makes_transparent_mov(tmp_path):
    from PIL import Image
    asset = tmp_path / "a.png"
    Image.new("RGBA", (200, 200), (255, 0, 0, 255)).save(asset)
    out = tmp_path / "pop.mov"
    res = popups.render_popup_clip(str(asset), str(out), hold=0.4, box=240)
    assert res == str(out) and out.exists() and out.stat().st_size > 1000
    from moviepy import VideoFileClip
    with VideoFileClip(str(out)) as c:
        # rein 0.2 + hold 0.4 + raus 0.15 = 0.75s
        assert 0.6 <= c.duration <= 0.95
    # Alpha-Korrektheit: qtrle-Codec muss echte Transparenz tragen.
    # has_mask=True lässt MoviePy den RGBA-Stream als Clip+Maske dekodieren.
    # Ecke (0,0) ist stets außerhalb des skalierten Assets → muss voll transparent (0.0) sein.
    # Bildmitte liegt im Hold-Frame stets im Asset → muss voll opak (1.0) sein.
    with VideoFileClip(str(out), has_mask=True) as c:
        assert c.mask is not None, "mov has no alpha channel — qtrle render misconfigured"
        hold_mid = popups.POP_IN + 0.4 / 2  # Mitte der Hold-Phase
        mask_frame = c.mask.get_frame(hold_mid)  # shape (H, W), values 0.0–1.0
        assert mask_frame[0, 0] < 0.05, f"corner should be transparent, got {mask_frame[0,0]}"
        cx, cy = mask_frame.shape[1] // 2, mask_frame.shape[0] // 2
        assert mask_frame[cy, cx] > 0.95, f"center should be opaque, got {mask_frame[cy,cx]}"


def _mk_clip(tmp_path, name="x.mov"):
    p = tmp_path / name
    p.write_bytes(b"x" * 100)
    return str(p)


def test_build_popups_matches_emoji_and_caps(tmp_path, monkeypatch):
    # 3 Szenen je 2s; nur Szene 0 + 2 haben Popups.
    scenes = [
        {"text": "your mind breaks", "shot": "s", "popup": {"word": "mind", "kind": "emoji", "value": "🤯"}},
        {"text": "nothing here", "shot": "s"},
        {"text": "see saturn now", "shot": "s", "popup": {"word": "saturn", "kind": "photo", "value": "Saturn"}},
    ]
    words = [("your", 0.0, 0.3), ("mind", 0.3, 0.8), ("breaks", 0.8, 1.4),
             ("nothing", 2.0, 2.5), ("here", 2.5, 3.0),
             ("see", 4.0, 4.3), ("saturn", 4.3, 4.9), ("now", 4.9, 5.4)]
    clips = [(_mk_clip(tmp_path), 2.0)] * 3
    monkeypatch.setattr(popups, "resolve_emoji", lambda c, d: str(tmp_path / "e.png"))
    monkeypatch.setattr(popups, "_fetch_photo", lambda val, out_dir, conf: str(tmp_path / "ph.jpg"))
    monkeypatch.setattr(popups, "sticker_card", lambda src, out, **k: out)
    monkeypatch.setattr(popups, "render_popup_clip",
                        lambda asset, out, **k: (open(out, "wb").write(b"m" * 50), out)[1])
    specs = popups.build_popups(scenes, words, clips, str(tmp_path), conf={}, cache_dir=str(tmp_path))
    assert len(specs) == 2
    assert abs(specs[0].start_s - 0.3) < 1e-6      # 'mind'
    assert abs(specs[1].start_s - 4.3) < 1e-6      # 'saturn'
    # Safe-Zone: Y im oberen Mittelband (~20-40% von 1920 = 384..768)
    assert 300 <= specs[0].y <= 800
    # abwechselnd links/rechts -> X verschieden
    assert specs[0].x != specs[1].x


def test_build_popups_failsoft_when_word_absent(tmp_path, monkeypatch):
    scenes = [{"text": "abc", "shot": "s", "popup": {"word": "zzz", "kind": "emoji", "value": "🤯"}}]
    words = [("abc", 0.0, 0.5)]
    clips = [(_mk_clip(tmp_path), 2.0)]
    monkeypatch.setattr(popups, "resolve_emoji", lambda c, d: str(tmp_path / "e.png"))
    monkeypatch.setattr(popups, "render_popup_clip", lambda asset, out, **k: out)
    assert popups.build_popups(scenes, words, clips, str(tmp_path), conf={}, cache_dir=str(tmp_path)) == []


def test_build_popups_failsoft_when_resolve_emoji_returns_none(tmp_path, monkeypatch):
    """Emoji path: word IS present, but resolve_emoji returns None -> no popup (fail-soft)."""
    scenes = [{"text": "mind blown", "shot": "s", "popup": {"word": "mind", "kind": "emoji", "value": "🤯"}}]
    words = [("mind", 0.0, 0.5), ("blown", 0.5, 1.0)]
    clips = [(_mk_clip(tmp_path), 2.0)]
    monkeypatch.setattr(popups, "resolve_emoji", lambda c, d: None)
    monkeypatch.setattr(popups, "render_popup_clip", lambda asset, out, **k: out)
    assert popups.build_popups(scenes, words, clips, str(tmp_path), conf={}, cache_dir=str(tmp_path)) == []


def test_sfx_pack_has_pop_slot():
    from backend.editing import sfx
    assert "pop" in sfx.PACK
    assert "pop" in sfx.QUERIES

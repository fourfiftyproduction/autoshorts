from backend.editing import captions


def test_hex_to_ass_converts_rgb_to_bgr():
    # #RRGGBB -> &HBBGGRR&
    assert captions._hex_to_ass("#FF8800") == r"\c&H0088FF&"
    assert captions._hex_to_ass("00FF00") == r"\c&H00FF00&"


def test_hex_to_ass_bad_input_falls_back_yellow():
    assert captions._hex_to_ass("nonsense") == r"\c&H00FFFF&"
    assert captions._hex_to_ass("") == r"\c&H00FFFF&"


def test_write_ass_uses_brand_font_and_highlight(tmp_path):
    words = [("Hello", 0.0, 0.5), ("world", 0.5, 1.0)]
    out = str(tmp_path / "c.ass")
    captions.write_ass(words, out, font="Montserrat", highlight="#FF0000")
    text = open(out, encoding="utf-8").read()
    assert "Style: Cap,Montserrat," in text          # Brand-Font in Style-Zeile
    assert r"\3c&H0000FF&" in text                    # rotes Highlight jetzt als Glow (\3c, BGR)


def test_write_ass_defaults_without_brand(tmp_path):
    words = [("Hi", 0.0, 0.5)]
    out = str(tmp_path / "d.ass")
    captions.write_ass(words, out)
    text = open(out, encoding="utf-8").read()
    assert "Style: Cap,Arial Black," in text
    assert r"\3c&HB73385&" in text                    # Default Brand-Purpur Glow

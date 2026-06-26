from backend.editing import captions


WORDS = [("This", 0.0, 0.3), ("is", 0.3, 0.45), ("absolutely", 0.45, 1.1),
         ("insane", 1.1, 1.6), ("right", 1.6, 1.9), ("now", 1.9, 2.2)]


def test_group_lines_max_words():
    lines = captions.group_words(WORDS, max_words=3)
    assert len(lines) == 2 and len(lines[0]) == 3


def test_ass_contains_karaoke_tags(tmp_path):
    out = tmp_path / "c.ass"
    captions.write_ass(WORDS, str(out), play_res=(1080, 1920))
    text = out.read_text(encoding="utf-8")
    assert "[Script Info]" in text and "Dialogue:" in text
    assert r"\3c&HB73385&" in text  # aktives Wort: Brand-Purpur Glow (ASS = BGR)
    assert r"\blur" in text and r"\t(0,120" in text  # Glow + Pop-in-Animation
    assert "ABSOLUTELY" in text


def test_ass_strips_override_breaking_chars(tmp_path):
    out = tmp_path / "c.ass"
    captions.write_ass([("br{ace}", 0.0, 0.5), ("back\\slash", 0.5, 1.0)], str(out))
    text = out.read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("Dialogue:"):
            assert line.count("{") == line.count("}")


def _event_times(ass_text: str) -> list:
    """Parst Dialogue-Zeilen -> [(start_s, end_s)] in Reihenfolge."""
    def to_s(ts: str) -> float:
        h, m, rest = ts.split(":")
        s, c = rest.split(".")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(c) / 100
    out = []
    for line in ass_text.splitlines():
        if line.startswith("Dialogue:"):
            _, start, end, *_ = line[len("Dialogue:"):].split(",", 3)
            out.append((to_s(start.strip()), to_s(end.strip())))
    return out


def test_events_tile_without_gaps_or_overlaps(tmp_path):
    # Wort-Timings mit Lücke in-Zeile (0.30->0.50) und Sprechpause zwischen
    # Zeilen (1.10->1.80). Karaoke-Events muessen lueckenlos kacheln, sonst
    # blinkt die Zeile in den Pausen weg.
    words = [("a", 0.0, 0.20), ("b", 0.30, 0.50), ("c", 0.55, 1.10),
             ("d", 1.80, 2.00), ("e", 2.05, 2.30)]
    out = tmp_path / "c.ass"
    captions.write_ass(words, str(out), max_words=3)
    ev = _event_times(out.read_text(encoding="utf-8"))
    # Aufeinanderfolgende Events: Ende == Start des naechsten (keine Luecke, kein Overlap)
    for (s0, e0), (s1, e1) in zip(ev, ev[1:]):
        assert abs(e0 - s1) < 1e-6, f"Luecke/Overlap: {e0} -> {s1}"
    # Erstes Event startet beim ersten Wort, letztes endet beim letzten Wort
    assert abs(ev[0][0] - 0.0) < 1e-6
    assert abs(ev[-1][1] - 2.30) < 1e-6


def test_pop_does_not_change_horizontal_scale(tmp_path):
    # Horizontaler Jitter: \fscx aendert die Glyph-Breite -> libass zentriert die
    # Zeile bei jedem aktiven Wort neu -> Nachbarwoerter springen. Der Pop darf
    # daher NUR vertikal (\fscy) animieren, \fscx bleibt konstant 100.
    out = tmp_path / "c.ass"
    captions.write_ass(WORDS, str(out))
    text = out.read_text(encoding="utf-8")
    assert r"\t(0,120,\fscy115)" in text       # Pop nur vertikal
    assert r"\fscx115" not in text             # keine horizontale Skalierung -> kein Re-Center


def test_words_from_submaker_converts_units():
    class FakeSM:
        offset = [(0, 3_000_000), (3_000_000, 4_500_000)]
        subs = ["Hello", "world"]
    words = captions.words_from_submaker(FakeSM())
    assert words[0] == ("Hello", 0.0, 0.3)

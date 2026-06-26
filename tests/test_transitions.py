from backend.editing import sfx, transitions


def test_pick_returns_known_transition():
    t = transitions.pick(seed=42)
    assert t.xfade in transitions.XFADE_NAMES.values()
    assert 0.15 <= t.duration <= 0.5


def test_each_transition_has_sfx_category():
    for name in transitions.XFADE_NAMES:
        assert name in sfx.PAIRING


def test_xfade_filter_string():
    t = transitions.Transition(name="whip_pan", xfade="smoothleft", duration=0.25)
    f = transitions.xfade_filter(t, offset=4.75, in_a="[v0]", in_b="[v1]", out="[x1]")
    assert f == "[v0][v1]xfade=transition=smoothleft:duration=0.25:offset=4.75[x1]"

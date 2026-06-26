import subprocess
from pathlib import Path

from backend.editing import compose
from backend.ffmpeg_util import get_ffmpeg


def _color_clip(path: Path, color: str, seconds: float):
    subprocess.run([get_ffmpeg(), "-y", "-f", "lavfi",
                    "-i", f"color=c={color}:s=540x960:d={seconds}:r=30",
                    "-pix_fmt", "yuv420p", str(path)], check=True, capture_output=True)


def _silence(path: Path, seconds: float):
    subprocess.run([get_ffmpeg(), "-y", "-f", "lavfi",
                    "-i", f"anullsrc=r=44100:cl=stereo:d={seconds}",
                    str(path)], check=True, capture_output=True)


def test_compose_rejects_empty_clips(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="at least one clip"):
        compose.compose(clips=[], voice_path="v.mp3", ass_path="c.ass",
                        out_path=str(tmp_path / "o.mp4"), bgm_path=None, sfx_map={})


def test_norm_punch_is_animated():
    f = compose._norm(1, punch=True)
    assert "1-n/" in f and "out_w" in f


def test_bgm_loudness_normalized_before_mix(tmp_path, monkeypatch):
    # Jamendo-Master sind ~10 dB lauter als die kuratierten Pool-Songs. Ohne
    # Normalisierung sitzt die BGM bei fixem volume=0.2 viel zu heiss -> dominiert
    # + der Sidechain duckt sie dramatisch (hoerbares Pumpen). Die BGM-Spur MUSS
    # vor volume/sidechain auf eine feste Lautheit gebracht werden, damit jede
    # Quelle gleich klingt.
    captured = {}

    class _R:
        returncode = 0
        stderr = ""
        stdout = ""

    def fake_run(cmd, **kw):
        if "-filter_complex" in cmd:
            captured["cmd"] = cmd
        return _R()

    monkeypatch.setattr(compose.subprocess, "run", fake_run)
    compose.compose(clips=[("a.mp4", 4.0)], voice_path="v.mp3", ass_path="c.ass",
                    out_path=str(tmp_path / "o.mp4"), bgm_path="bgm.mp3",
                    sfx_map={}, seed=1)
    fc = captured["cmd"][captured["cmd"].index("-filter_complex") + 1]
    # bgm ist Input 2 (1 clip + voice). Seine Branch muss loudnorm VOR volume haben.
    assert "[2:a]loudnorm" in fc, f"BGM not loudness-normalized: {fc}"


def test_compose_produces_video(tmp_path):
    c1, c2 = tmp_path / "a.mp4", tmp_path / "b.mp4"
    _color_clip(c1, "red", 4); _color_clip(c2, "blue", 4)
    voice = tmp_path / "v.mp3"; _silence(voice, 7)
    ass = tmp_path / "c.ass"
    from backend.editing.captions import write_ass
    write_ass([("HELLO", 0.5, 1.0), ("WORLD", 1.0, 1.5)], str(ass))
    out = tmp_path / "out.mp4"
    compose.compose(
        clips=[(str(c1), 4.0), (str(c2), 4.0)],
        voice_path=str(voice), ass_path=str(ass),
        out_path=str(out), bgm_path=None, sfx_map={}, seed=1)
    assert out.exists() and out.stat().st_size > 10_000
    # Dauer pruefen via moviepy (kein ffprobe vorhanden)
    from moviepy import VideoFileClip  # ggf. moviepy.editor bei moviepy 1.x
    with VideoFileClip(str(out)) as clip:
        assert 7.0 <= clip.duration < 8.5  # 8s minus xfade-Ueberlapp; voice-limited to 7s


def test_compose_accepts_watermark_path_param():
    import inspect
    from backend.editing import compose
    sig = inspect.signature(compose.compose)
    assert "watermark_path" in sig.parameters
    assert sig.parameters["watermark_path"].default == compose.WATERMARK_PATH


def test_compose_accepts_popups_param():
    import inspect
    sig = inspect.signature(compose.compose)
    assert "popups" in sig.parameters
    assert sig.parameters["popups"].default == ()


def test_compose_overlays_popup_with_enable_window(tmp_path, monkeypatch):
    from backend.editing.popups import PopupSpec
    captured = {}
    class _R:
        returncode = 0; stderr = ""; stdout = ""
    def fake_run(cmd, **kw):
        if "-filter_complex" in cmd:
            captured["cmd"] = cmd
        return _R()
    monkeypatch.setattr(compose.subprocess, "run", fake_run)
    pop = PopupSpec(clip_path="pop0.mov", start_s=1.0, end_s=2.3, x=200, y=500)
    compose.compose(clips=[("a.mp4", 4.0)], voice_path="v.mp3", ass_path="c.ass",
                    out_path=str(tmp_path / "o.mp4"), bgm_path=None,
                    sfx_map={"pop": "pop.wav"}, seed=1, popups=[pop])
    cmd = captured["cmd"]
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "pop0.mov" in cmd                       # Popup als Input
    assert "enable='between(t,1.0,2.3)'" in fc     # Overlay-Zeitfenster
    assert "overlay=200:500" in fc                 # Position
    assert "format=rgba" in fc                     # Alpha-Kanal erhalten (sonst Transparenz verloren)
    assert "setpts=PTS-STARTPTS+1.0/TB" in fc      # Popup erscheint bei start_s, nicht bei t=0


def test_compose_no_popups_is_unchanged(tmp_path, monkeypatch):
    captured = {}
    class _R:
        returncode = 0; stderr = ""; stdout = ""
    def fake_run(cmd, **kw):
        if "-filter_complex" in cmd: captured["cmd"] = cmd
        return _R()
    monkeypatch.setattr(compose.subprocess, "run", fake_run)
    compose.compose(clips=[("a.mp4", 4.0)], voice_path="v.mp3", ass_path="c.ass",
                    out_path=str(tmp_path / "o.mp4"), bgm_path=None, sfx_map={}, seed=1)
    fc = captured["cmd"][captured["cmd"].index("-filter_complex") + 1]
    assert "between(t," not in fc                  # kein Popup-Overlay ohne popups

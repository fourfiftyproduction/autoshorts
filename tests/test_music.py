from pathlib import Path

from backend.editing import music


def test_pool_fallback_when_no_mood(monkeypatch, tmp_path):
    song = tmp_path / "output000.mp3"; song.write_bytes(b"x")
    monkeypatch.setattr(music, "SONG_DIR", tmp_path)
    path, credit = music.pick_bgm(seed=1)
    assert path == str(song) and credit is None


def test_jamendo_used_when_mood_and_source(monkeypatch, tmp_path):
    monkeypatch.setattr(music.cfg, "load_settings",
                        lambda: {"music_source": "jamendo"})
    cred = {"track": "T", "artist": "B", "license": "CC BY"}

    def fake_fetch(mood, dest, key=None):
        Path(dest).write_bytes(b"m" * 2000); return cred

    monkeypatch.setattr(music.jamendo, "fetch", fake_fetch)
    monkeypatch.setattr(music.jamendo, "api_key", lambda: "K")
    monkeypatch.setattr(music, "MUSIC_TMP", tmp_path)
    path, credit = music.pick_bgm(seed=1, mood="epic cinematic")
    assert credit == cred and Path(path).exists()


def test_jamendo_failure_falls_back_to_pool(monkeypatch, tmp_path):
    song = tmp_path / "output001.mp3"; song.write_bytes(b"x")
    monkeypatch.setattr(music, "SONG_DIR", tmp_path)
    monkeypatch.setattr(music.cfg, "load_settings",
                        lambda: {"music_source": "jamendo"})
    monkeypatch.setattr(music.jamendo, "api_key", lambda: "K")
    monkeypatch.setattr(music.jamendo, "fetch", lambda mood, dest, key=None: None)
    monkeypatch.setattr(music, "MUSIC_TMP", tmp_path)
    path, credit = music.pick_bgm(seed=1, mood="epic")
    assert path == str(song) and credit is None

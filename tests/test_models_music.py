from backend.models import VideoItem


def test_videoitem_has_music_fields():
    v = VideoItem(channel_id=1, music_mood="epic cinematic")
    assert v.music_mood == "epic cinematic"
    assert v.music_credit == ""   # default

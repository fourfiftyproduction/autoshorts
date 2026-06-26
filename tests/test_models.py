from backend.db import init_db, get_session
from backend.models import VideoItem, Channel, State


def test_states_exist():
    assert State.IDEA == "idea"
    assert State.FAILED == "failed"


def test_create_item(tmp_path):
    init_db(tmp_path / "t.db")
    with get_session() as s:
        ch = Channel(name="ai-tech", niche="AI/Tech", language="en",
                     voice_name="en-US-AvaNeural-Female")
        s.add(ch)
        s.commit()
        item = VideoItem(channel_id=ch.id, topic="Test", state=State.IDEA)
        s.add(item)
        s.commit()
        assert item.id is not None
        assert item.state == State.IDEA


def test_channel_has_slug(tmp_path):
    from backend import db
    from backend.models import Channel
    db.init_db(tmp_path / "slug.db")
    with db.get_session() as s:
        ch = Channel(name="fourfifty ocean", slug="ocean")
        s.add(ch); s.commit(); s.refresh(ch)
        assert ch.slug == "ocean"

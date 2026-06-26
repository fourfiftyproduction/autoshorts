from backend import db
from backend.models import Channel, State, VideoItem
from backend.worker import process_one


def _setup(tmp_path):
    db.init_db(tmp_path / "w.db")
    with db.get_session() as s:
        ch = Channel(name="c"); s.add(ch); s.commit()
        item = VideoItem(channel_id=ch.id, topic="T", state=State.IDEA)
        s.add(item); s.commit(); s.refresh(item)
        return item.id


def test_process_one_advances_state(tmp_path):
    item_id = _setup(tmp_path)
    handlers = {State.IDEA: lambda item: State.SCRIPTED}
    gates = {"script_review": True, "video_review": True, "publish_approval": True}
    process_one(handlers, gates)
    with db.get_session() as s:
        assert s.get(VideoItem, item_id).state == State.SCRIPT_REVIEW


def test_handler_exception_sets_failed(tmp_path):
    item_id = _setup(tmp_path)
    def boom(item): raise RuntimeError("kaputt")
    process_one({State.IDEA: boom}, {"script_review": True,
                "video_review": True, "publish_approval": True})
    with db.get_session() as s:
        it = s.get(VideoItem, item_id)
        assert it.state == State.FAILED
        assert "kaputt" in it.error_message
        assert it.prev_state == State.IDEA

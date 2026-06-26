from backend.models import State, VideoItem


def test_videoitem_has_approval_fields():
    it = VideoItem(channel_id=1)
    assert it.discord_message_id is None
    assert it.publish_at is None


def test_new_state_constants_exist():
    assert State.AWAITING_APPROVAL == "awaiting_approval"
    assert State.SCHEDULED == "scheduled"
    assert State.REJECTED == "rejected"
    assert State.EXPIRED == "expired"

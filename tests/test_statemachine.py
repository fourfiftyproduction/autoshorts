import pytest

from backend.models import State
from backend.statemachine import after_step, approve, can_retry, TransitionError

GATES_ON = {"script_review": True, "video_review": True, "publish_approval": True}
GATES_OFF = {"script_review": False, "video_review": False, "publish_approval": False}


def test_scripted_waits_at_gate_when_on():
    assert after_step(State.SCRIPTED, GATES_ON) == State.SCRIPT_REVIEW


def test_scripted_skips_gate_when_off():
    assert after_step(State.SCRIPTED, GATES_OFF) == State.RENDERING


def test_rendered_routes_through_both_gates():
    assert after_step(State.RENDERED, GATES_ON) == State.VIDEO_REVIEW
    assert after_step(State.RENDERED, GATES_OFF) == State.PUBLISHING


def test_approve_from_review_states():
    assert approve(State.SCRIPT_REVIEW) == State.RENDERING
    assert approve(State.VIDEO_REVIEW) == State.PUBLISH_APPROVAL
    assert approve(State.PUBLISH_APPROVAL) == State.PUBLISHING


def test_approve_invalid_state_raises():
    with pytest.raises(TransitionError):
        approve(State.RENDERING)


def test_can_retry_only_failed():
    assert can_retry(State.FAILED) and not can_retry(State.IDEA)

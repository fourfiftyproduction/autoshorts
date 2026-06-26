from backend.models import State


class TransitionError(Exception):
    pass


# Nach Abschluss eines Worker-Steps: wohin als naechstes (gate-abhaengig)?
def after_step(done_state: str, gates: dict) -> str:
    if done_state == State.SCRIPTED:
        return State.SCRIPT_REVIEW if gates["script_review"] else State.RENDERING
    if done_state == State.RENDERED:
        if gates["video_review"]:
            return State.VIDEO_REVIEW
        return State.PUBLISH_APPROVAL if gates["publish_approval"] else State.PUBLISHING
    raise TransitionError(f"no post-step routing from {done_state}")


_APPROVE = {
    State.SCRIPT_REVIEW: State.RENDERING,
    State.VIDEO_REVIEW: State.PUBLISH_APPROVAL,
    State.PUBLISH_APPROVAL: State.PUBLISHING,
}


def approve(state: str) -> str:
    if state not in _APPROVE:
        raise TransitionError(f"cannot approve from {state}")
    return _APPROVE[state]


def can_retry(state: str) -> bool:
    return state == State.FAILED


# States, die der Worker aktiv verarbeitet:
WORKABLE = {State.IDEA, State.RENDERING, State.PUBLISHING}

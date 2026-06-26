import asyncio
import traceback
from datetime import datetime, timezone

from loguru import logger
from sqlmodel import select

from backend import settings as cfg
from backend.db import get_session
from backend.models import State, VideoItem
from backend.statemachine import WORKABLE, after_step


def process_one(handlers: dict, gates: dict) -> bool:
    """Ein workable Item verarbeiten. True wenn eins verarbeitet wurde."""
    with get_session() as s:
        item = s.exec(
            select(VideoItem)
            .where(VideoItem.state.in_(WORKABLE))  # type: ignore[attr-defined]
            .order_by(VideoItem.id)                 # explizites FIFO statt impliziter rowid-Reihenfolge
        ).first()
        if not item:
            return False
        item_id, state = item.id, item.state

    handler = handlers.get(state)
    if handler is None:
        return False
    try:
        with get_session() as s:
            item = s.get(VideoItem, item_id)
            if item is None or item.state != state:
                return False
            done_state = handler(item)
            if done_state in (State.RENDERED, State.SCRIPTED):
                item.state = after_step(done_state, gates)
            else:
                item.state = done_state
            item.updated_at = datetime.now(timezone.utc)
            s.add(item); s.commit()
    except Exception as e:
        logger.error(f"item {item_id} failed in {state}: {e}\n{traceback.format_exc()}")
        with get_session() as s:
            item = s.get(VideoItem, item_id)
            item.prev_state = state
            item.state = State.FAILED
            item.error_message = f"{state}: {e}"
            s.add(item); s.commit()
    return True


def default_handlers() -> dict:
    from backend.pipeline import publish, render, script
    return {
        State.IDEA: script.run,        # idea -> scripted (Skript+Storyboard)
        State.RENDERING: render.run,   # rendering -> rendered
        State.PUBLISHING: publish.run, # publishing -> published
    }


async def worker_loop():
    handlers = None
    logger.info("worker loop started")
    while True:
        try:
            if handlers is None:
                handlers = default_handlers()
            gates = cfg.load_settings()["gates"]
            busy = await asyncio.to_thread(process_one, handlers, gates)
        except Exception as e:
            logger.error(f"worker tick crashed: {e}")
            busy = False
        await asyncio.sleep(0.5 if busy else 3.0)

"""Aeussere Schleife der Loop-Engine: Analytics -> STATE-Lehren.

Liest die eigene YouTube-Performance (VideoItem + VideoStat) je Kanal und destilliert
per LLM channel-spezifische Lehren ins STATE (`backend.loop.state`). Damit kippt die
Generierung mit der Zeit Richtung dessen, was bei DIESEM Kanal real funktioniert.

Reiner DB-Lesepfad + ein LLM-Call je Kanal. Selten aufgerufen (Default woechentlich,
Analytics laggt ~48h), gebudgetet (min. Anzahl ausgewerteter Videos) und komplett
fail-soft: kein Datensignal / kaputter LLM -> {} und das bisherige STATE bleibt.
"""
import json
import re

from loguru import logger
from sqlmodel import select

from backend import settings as cfg
from backend.loop import state


PROMPT = """You are a YouTube growth analyst for ONE faceless short-video channel.
Below are recent videos with their REAL performance. Find what actually works for THIS channel.

Niche: {niche}
Videos (topic | hook_format | retention% | CTR% | views):
{rows}

From the DATA (not generic advice): compare the high-retention / high-CTR videos against
the weak ones and distill concrete, channel-specific, falsifiable lessons.

Return ONLY JSON (each list max 5 short phrases):
{{"winning_hooks": ["..."], "winning_topics": ["..."], "title_patterns": ["..."], "avoid": ["..."], "notes": "<=40 words: the single biggest lever"}}"""


def _llm(prompt: str) -> str:
    from backend.llm import generate
    order = cfg.load_settings().get("judge_llm_order") or None
    return generate(prompt, order=order)


def _gather(channel_id: int, limit: int = 40):
    """(niche, rows) — die juengsten Videos des Kanals MIT echter Analytics (retention)."""
    from backend.db import get_session
    from backend.models import Channel, VideoItem, VideoStat
    rows = []
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        niche = (ch.config().get("niche") if ch else "") or ""
        items = s.exec(
            select(VideoItem).where(VideoItem.channel_id == channel_id)
            .order_by(VideoItem.id.desc()).limit(limit)
        ).all()
        for it in items:
            vs = s.get(VideoStat, it.id)
            if not vs or vs.avg_view_pct is None:   # nur Videos mit echtem Retention-Wert
                continue
            rows.append({"topic": it.topic, "hook_format": it.hook_format,
                         "retention": vs.avg_view_pct, "ctr": vs.ctr,
                         "views": vs.views or 0})
    return niche, rows


def _fmt_rows(rows: list) -> str:
    out = []
    for r in rows:
        ret = f"{r['retention']:.0f}" if r["retention"] is not None else "?"
        ctr = f"{r['ctr']:.1f}" if r["ctr"] is not None else "?"
        out.append(f"- {r['topic'][:80]} | {r['hook_format'] or '?'} | {ret} | {ctr} | {r['views']}")
    return "\n".join(out)


def analyze_channel(channel_id: int, min_videos: int = 8) -> dict:
    """Lehren fuer EINEN Kanal aus seiner Analytics ziehen + ins STATE schreiben.
    Gibt die geschriebenen Lehren zurueck oder {} (zu wenig Daten / fail-soft)."""
    niche, rows = _gather(channel_id)
    if len(rows) < min_videos:
        logger.info(f"analyst ch {channel_id}: {len(rows)} analyzed videos (<{min_videos}) -> skip")
        return {}
    try:
        raw = _llm(PROMPT.format(niche=niche, rows=_fmt_rows(rows)))
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            raise ValueError(f"analyst: no JSON in {raw[:160]}")
        lessons = json.loads(m.group(0))
    except Exception as e:  # noqa: BLE001 — Analyst darf NIE etwas brechen
        logger.warning(f"analyst ch {channel_id} failed: {e}")
        return {}
    lessons["n_videos"] = len(rows)
    return state.update_lessons(channel_id, lessons)


def run_all() -> int:
    """Analyst fuer alle Kanaele (vom Scheduler aufgerufen). Fail-soft je Kanal.
    Gibt die Zahl aktualisierter Kanaele zurueck."""
    from backend.db import get_session
    from backend.models import Channel
    s = cfg.load_settings()
    min_v = int(s.get("loop_analyst_min_videos", 8) or 8)
    with get_session() as sess:
        ids = [ch.id for ch in sess.exec(select(Channel)).all()]
    n = 0
    for cid in ids:
        try:
            if analyze_channel(cid, min_videos=min_v):
                n += 1
        except Exception as e:  # noqa: BLE001
            logger.error(f"analyst run_all ch {cid} crashed: {e}")
    logger.info(f"analyst run_all: updated {n}/{len(ids)} channels")
    return n

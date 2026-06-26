"""Ideen-Generierung als wiederverwendbare Funktion — genutzt vom HTTP-Endpoint
(`/api/channels/{id}/generate_ideas`) und vom Tages-Scheduler (`backend/scheduler.py`)."""
import json

from sqlmodel import select

from backend import settings as cfg
from backend.db import get_session
from backend.models import Channel, VideoItem


class GenerationError(Exception):
    """Fachlicher Fehler bei der Ideen-Generierung (Channel fehlt, LLM/JSON kaputt)."""


# Wieviele zuletzt erzeugte Topics dem LLM als "schon abgedeckt" mitgegeben werden,
# damit sich Themen nicht tagein-tagaus wiederholen.
_RECENT_TOPICS_LIMIT = 40


def _recent_topics(session, channel_id: int, limit: int = _RECENT_TOPICS_LIMIT) -> list[str]:
    """Die zuletzt erzeugten Topics dieses Channels (neueste zuerst) als Dedup-Input."""
    rows = session.exec(
        select(VideoItem.topic)
        .where(VideoItem.channel_id == channel_id)
        .order_by(VideoItem.id.desc())
        .limit(limit)
    ).all()
    return [t for t in rows if t]


def _ingest_papers(n: int, paper_feeds: list[str] | None, avoid: list[str] | None) -> list[dict]:
    """`n` Topics, die direkt aus echten arxiv-Papern verdichtet werden
    (ingest.from_source liest den Paper-Inhalt, nicht nur den Titel). Dedupt gegen
    `avoid`. Komplett fail-soft: jede Quelle/jedes Paper das scheitert wird uebersprungen."""
    if n <= 0 or not paper_feeds:
        return []
    from backend.pipeline import ideas, ingest
    seen = {a.lower() for a in (avoid or []) if a}
    out: list[dict] = []
    for feed in paper_feeds:
        if len(out) >= n:
            break
        try:
            entries = ideas._fetch_arxiv_entries(feed, limit=n * 4)
        except Exception as e:  # noqa: BLE001 — Quelle darf den Lauf nie brechen
            from loguru import logger
            logger.warning(f"paper ingest: arxiv feed '{feed}' failed: {e}")
            continue
        for ent in entries:
            if len(out) >= n:
                break
            url = ent.get("url")
            if not url:
                continue
            try:
                idea = ingest.from_source(url)
            except Exception as e:  # noqa: BLE001
                from loguru import logger
                logger.warning(f"paper ingest: {url} failed: {e}")
                continue
            topic = (idea.get("topic") or "").strip()
            if not topic or topic.lower() in seen:
                continue
            seen.add(topic.lower())
            out.append(idea)
    return out


def create_ideas(channel_id: int, count: int) -> list[int]:
    """Generiert `count` Ideen für den Channel, legt VideoItems (State=idea) an
    und gibt deren IDs zurück. Wirft GenerationError bei fachlichen Fehlern."""
    from backend.pipeline import ideas, virality
    with get_session() as s:
        ch = s.get(Channel, channel_id)
        if not ch:
            raise GenerationError(f"channel {channel_id} not found")
        from backend.pipeline import brand
        from backend.loop import state
        niche = ch.config().get("niche") or ch.niche or ch.name
        brand_block = brand.prompt_block(channel_id)
        lessons = state.prompt_block(channel_id)   # Loop-STATE (inert ohne loop_state_inject)
        if lessons:
            brand_block = f"{brand_block}\n\n{lessons}" if brand_block else lessons
        avoid = _recent_topics(s, channel_id)
        paper_feeds = ch.config().get("paper_feeds") or None
        news_feeds = ch.config().get("news_feeds") or None
        # Anteil der Tagesquote, der aus echten Papern (ingest) statt News kommt.
        paper_n = min(max(int(ch.config().get("paper_ingest_count", 0) or 0), 0), count)
        news_n = count - paper_n
        # Loop-Engine: Ideen ueber-generieren, damit der Virality-Judge echte Auswahl hat
        # (erzeuge count*factor in EINEM Call, behalte danach die staerksten count).
        # Default aus -> gen_n == news_n -> exakt bisheriges Verhalten.
        lset = cfg.load_settings()
        select = bool(lset.get("loop_idea_select"))
        gen_n = news_n
        if select and news_n > 0:
            factor = max(1.0, float(lset.get("idea_overgenerate_factor", 2.0) or 1.0))
            gen_n = max(news_n, int(round(news_n * factor)))
        try:
            idea_list = (ideas.generate(niche, gen_n, brand_block=brand_block,
                                        avoid=avoid, paper_feeds=paper_feeds,
                                        news_feeds=news_feeds)
                         if gen_n > 0 else [])
        except (ValueError, RuntimeError, json.JSONDecodeError) as e:
            raise GenerationError(f"idea generation failed: {e}") from e
        # Paper-Ingest ist additiv + fail-soft: scheitert er, bleibt der News-Anteil.
        idea_list += _ingest_papers(paper_n, paper_feeds, avoid)
        if not idea_list:
            raise GenerationError("idea generation produced no topics")
        idea_list = virality.score(idea_list, niche=niche)  # rankt absteigend
        if select:
            # die staerksten `count` behalten - bevorzugt ueber der Qualitaets-Latte,
            # aber nie weniger produzieren als verfuegbar (Produktion darf nie stocken).
            bar = int(lset.get("idea_quality_bar", 0) or 0)
            above = [i for i in idea_list if int(i.get("virality_score", 0) or 0) >= bar]
            idea_list = above[:count] if len(above) >= count else idea_list[:count]
        ids: list[int] = []
        for idea in idea_list:
            it = VideoItem(channel_id=channel_id, topic=idea["topic"],
                           hook_format=idea.get("hook_format", ""),
                           virality_score=idea.get("virality_score", 0),
                           virality_reason=idea.get("virality_reason", ""))
            s.add(it)
            s.commit()
            s.refresh(it)
            ids.append(it.id)
        return ids

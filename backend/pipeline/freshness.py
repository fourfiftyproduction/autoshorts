"""Frische-Kontext fuer die Skript-Stufe: haelt Skripte aktuell trotz LLM-Cutoff.

Modi (Setting `script_freshness`), tiefere fallen auf guenstigere zurueck:
- "off":      kein Kontext.
- "rss":      Google-News-Schlagzeilen zum Topic (gratis, kein Key, instant).
- "articles": echte Artikel-Bodies via Jina Reader (gratis) -> rss (~10-20s).
- "search":   Tavily-Grounding (Setting `tavily_api_key`, gratis 1000/mo) -> articles -> rss.
- "auto":     wie search, aber ohne Tavily-Key automatisch nur articles -> rss (gratis).
              Empfohlener Default: beste verfuegbare Quelle, nie kontextlos.

`search`/`auto` machen NUR einen kurzen Grounding-Call (Tavily, gratis bis 1000/mo);
das Skript selbst schreibt der LLM-Router (Claude-Abo primary, backend/llm.py).
`articles` holt die Artikel hinter den Schlagzeilen und extrahiert den Fliesstext
(Jina Reader `r.jina.ai`, gratis; trafilatura als Offline-Fallback). Jede Quelle ist fail-soft.
"""
from datetime import datetime, timezone

import httpx
from loguru import logger

from backend import settings as cfg
from backend.pipeline.ideas import _fetch_articles, _fetch_trends

_GROUNDING_TIMEOUT = 30
_TAVILY_URL = "https://api.tavily.com/search"
_JINA_BASE = "https://r.jina.ai/"
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
       "Accept-Language": "en-US,en;q=0.9",
       # EU-Consent-Wall ueberspringen (sonst landet der Redirect auf consent.google.com)
       "Cookie": "CONSENT=YES+cb.20210720-07-p0.en+FX+410; SOCS=CAESEwgDEgk"}


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def rss_block(topic: str, limit: int = 6) -> str:
    """Schlagzeilen-Block zum Topic. Leerer String wenn nichts/Failure."""
    try:
        heads = _fetch_trends(topic, limit=limit)
    except Exception as e:
        logger.warning(f"freshness rss fetch failed for '{topic}': {e}")
        heads = []
    if not heads:
        return ""
    lines = "\n".join(f"- {h}" for h in heads)
    return (f"Today is {_today()}. Real current headlines related to the topic "
            f"(use only what is relevant, never invent dates):\n{lines}")


def _jina_extract(url: str, max_chars: int = 1200) -> str:
    """Artikel-Body via Jina Reader (r.jina.ai) als sauberes LLM-Markdown. Gratis
    (keyless ~20 RPM; mit Setting `jina_api_key` mehr). '' bei Fehler -> Caller faellt
    auf trafilatura zurueck."""
    headers = {"User-Agent": "autoshorts/1.0", "X-Return-Format": "markdown"}
    key = cfg.load_settings().get("jina_api_key", "")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        r = httpx.get(_JINA_BASE + url, headers=headers, timeout=30, follow_redirects=True)
        r.raise_for_status()
    except httpx.HTTPError as e:
        logger.warning(f"freshness jina reader failed ({url}): {e}")
        return ""
    return (r.text or "").strip()[:max_chars]


def _trafilatura_extract(url: str, max_chars: int = 1200) -> str:
    """Offline-Fallback-Extraktion (kein externer Dienst). '' bei Fehler / fehlendem trafilatura."""
    try:
        import trafilatura
    except ImportError:
        return ""
    try:
        r = httpx.get(url, headers=_UA, timeout=20, follow_redirects=True)
        r.raise_for_status()
        body = trafilatura.extract(r.text, include_comments=False, include_tables=False)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"freshness trafilatura extract failed ({url}): {e}")
        return ""
    return (body or "").strip()[:max_chars]


def articles_block(topic: str, n: int = 3, per_chars: int = 600) -> str:
    """Bis n Artikel-Bodies hinter den News-Schlagzeilen, via Jina Reader
    (Fallback trafilatura). '' bei Failure."""
    try:
        arts = _fetch_articles(topic, limit=n * 3)
    except Exception as e:
        logger.warning(f"freshness articles fetch failed for '{topic}': {e}")
        return ""
    bodies = []
    for a in arts:
        if len(bodies) >= n:
            break
        body = _jina_extract(a["url"], max_chars=per_chars * 2) \
            or _trafilatura_extract(a["url"], max_chars=per_chars * 2)
        if body and body.strip():
            bodies.append(f"- {a['title']}: {body.strip()[:per_chars]}")
    if not bodies:
        return ""
    return (f"Today is {_today()}. Current facts from real news articles about the "
            f"topic (use only what is relevant, never invent dates):\n"
            + "\n".join(bodies))


def search_block(topic: str) -> str:
    """Gegroundete Fakten-Bullets via Tavily (Setting `tavily_api_key`, gratis bis
    1000/mo). '' ohne Key / bei Fehler -> Cascade faellt auf articles/rss. Ersetzt das
    fruehere (teure) Paid-Gemini-Grounding."""
    key = cfg.load_settings().get("tavily_api_key", "")
    if not key:
        logger.info("freshness search: kein tavily_api_key -> articles/rss")
        return ""
    payload = {"api_key": key, "query": topic, "search_depth": "basic",
               "topic": "news", "days": 21, "max_results": 5, "include_answer": True}
    try:
        r = httpx.post(_TAVILY_URL, json=payload, timeout=_GROUNDING_TIMEOUT)
        if r.status_code != 200:
            logger.warning(f"freshness tavily HTTP {r.status_code}")
            return ""
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        logger.warning(f"freshness tavily failed for '{topic}': {e}")
        return ""
    answer = (data.get("answer") or "").strip()
    bullets = [f"- {x.get('title', '').strip()}: {(x.get('content') or '').strip()[:200]}"
               for x in (data.get("results") or [])[:4] if x.get("title")]
    if not answer and not bullets:
        return ""
    body = "\n".join(p for p in (answer, "\n".join(bullets)) if p)
    return f"Today is {_today()}. Verified current facts about the topic:\n{body}"


def _first_nonempty(topic: str, *fns) -> str:
    """Erste Quelle, die einen nicht-leeren Block liefert (Cascade). '' wenn keine."""
    for fn in fns:
        try:
            block = fn(topic)
        except Exception as e:   # Quelle darf nie die Skript-Stufe brechen (fail-soft)
            logger.warning(f"freshness {getattr(fn, '__name__', fn)} failed: {e}")
            continue
        if block:
            return block
        logger.info(f"freshness {getattr(fn, '__name__', fn)} leer -> naechste Quelle")
    return ""


def context(topic: str, mode: str) -> str:
    """Frische-Block je Modus. Tiefere Modi fallen auf guenstigere zurueck, damit
    eine leere/teure Quelle nie ein komplett kontextloses Skript erzeugt:
    - auto:     search (nur mit Tavily-Key) -> articles (gratis) -> rss (gratis)
    - search:   search -> articles -> rss
    - articles: articles -> rss
    - rss:      rss
    - off:      kein Kontext."""
    if mode == "auto":
        return _first_nonempty(topic, search_block, articles_block, rss_block)
    if mode == "search":
        return _first_nonempty(topic, search_block, articles_block, rss_block)
    if mode == "articles":
        return _first_nonempty(topic, articles_block, rss_block)
    if mode == "rss":
        return rss_block(topic)
    return ""

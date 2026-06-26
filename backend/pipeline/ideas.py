import html
import json
import re
import urllib.parse
from datetime import datetime, timezone

import httpx
from loguru import logger

from backend.pipeline import brand


PROMPT = """Today is {today}. You generate viral short-video ideas for the niche "{niche}".
{brand}{research}
Current real headlines (what is genuinely trending RIGHT NOW — use as grounding):
{headlines}
{avoid}
Generate {count} short-video topic ideas. Hard rules:
- Ground each idea in the current headlines / what is actually happening now. No generic evergreen filler like "The Future of X" or "Top 5 gadgets".
- Each idea must be a genuinely DISTINCT subject and angle from every other idea in this batch AND from anything in the "already covered" list — different core subject, not the same fact reworded. If a trending headline was already covered, find a fresh angle or pick a different subject.
- Where platform research is given, steal the PATTERNS of the winners (angle type, title energy, curiosity mechanics) — never their exact topics or titles.
- NEVER invent or guess a year or date. Refer to recency as "right now" / "this week", never a specific year.
- Each topic = a scroll-stopping angle: contrarian, a surprising fact, a curiosity gap, or one concrete specific claim. It must make someone stop scrolling.
- Prefer angles built on a specific number or a vivid scale comparison (a fact the viewer can picture and screenshot) over vague superlatives — specificity is what gets shared and saved.
- Explainable in ~40 seconds with visuals.
- Mix hook formats: pattern_interrupt, curiosity_gap, direct_address.
- "topic" = the crisp angle itself, max 14 words, plain text (NO markdown/asterisks). NEVER reference the source, "the headlines", "a new study", "scientists say" or this feed — state the hook/claim directly (e.g. "A shrimp that punches with the heat of the sun's surface", NOT "The headlines talk about a shrimp that...").

Return ONLY a JSON array: [{{"topic": "...", "hook_format": "..."}}]"""


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _fetch_trends(niche: str, limit: int = 15) -> list[str]:
    """Aktuelle Schlagzeilen zur Nische via Google News RSS (gratis, kein Key)."""
    q = urllib.parse.quote(niche)
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    r = httpx.get(url, timeout=20, follow_redirects=True)
    r.raise_for_status()
    titles = [html.unescape(t).strip()
              for t in re.findall(r"<title>(.*?)</title>", r.text, re.DOTALL)]
    # Feed-/Channel-Titel rauswerfen ("Google News", '"query" - Google News')
    items = [t for t in titles if t and t != "Google News"
             and not t.endswith("- Google News")]
    return items[:limit]


def _fetch_rss_titles(feed_urls: list[str], per_feed: int = 6, total: int = 15) -> list[str]:
    """Aktuelle Schlagzeilen aus kuratierten RSS-Feeds (z.B. ScienceDaily-Topic-Feeds) —
    on-topic + gratis, deutlich hoehere Signalqualitaet als die generische News-Suche.
    Pro Feed bis `per_feed`, gesamt bis `total`. Fail-soft je Feed."""
    out: list[str] = []
    for url in feed_urls or []:
        if len(out) >= total:
            break
        try:
            r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                          timeout=20, follow_redirects=True)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001 — Quelle darf den Lauf nie brechen
            logger.warning(f"rss feed fetch failed '{url}': {e}")
            continue
        n = 0
        for block in re.findall(r"<item>(.*?)</item>", r.text, re.DOTALL):
            tm = re.search(r"<title>(.*?)</title>", block, re.DOTALL)
            if not tm:
                continue
            title = tm.group(1).replace("<![CDATA[", "").replace("]]>", "")
            title = html.unescape(re.sub(r"\s+", " ", title)).strip()
            if title:
                out.append(title)
                n += 1
            if n >= per_feed or len(out) >= total:
                break
    return out


def _unwrap_bing(link: str) -> str:
    """Bing-News-RSS verpackt Ziel-URLs in einen apiclick.aspx-Redirect mit dem echten
    Link im `url=`-Query-Param. Jina Reader lehnt diese bing.com-Wrapper ab (451), darum
    den echten Verlags-Link auspacken (Fallback: Original-Link)."""
    if "bing.com/news/apiclick" in link:
        try:
            real = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [""])[0]
        except Exception:  # noqa: BLE001
            real = ""
        if real:
            return real
    return link


def _fetch_articles(niche: str, limit: int = 6) -> list[dict]:
    """Titel UND Artikel-Link pro News-Item (fuer Body-Holen).

    Quelle: Bing News RSS — liefert direkte Verlags-Links (per 302-Redirect).
    Google News RSS scheidet aus: dessen Links sind verschluesselte JS-Wrapper
    ohne aufloesbaren Ziel-URL.
    """
    q = urllib.parse.quote(niche)
    url = f"https://www.bing.com/news/search?q={q}&format=RSS"
    r = httpx.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                  timeout=20, follow_redirects=True)
    r.raise_for_status()
    out = []
    for block in re.findall(r"<item>(.*?)</item>", r.text, re.DOTALL):
        tm = re.search(r"<title>(.*?)</title>", block, re.DOTALL)
        lm = re.search(r"<link>(.*?)</link>", block, re.DOTALL)
        if not tm or not lm:
            continue
        title = html.unescape(tm.group(1)).strip()
        link = _unwrap_bing(html.unescape(lm.group(1)).strip())
        if title and link and title != "Google News" and not title.endswith("- Google News"):
            out.append({"title": title, "url": link})
        if len(out) >= limit:
            break
    return out


# ---------- arxiv (keyless Atom-API) — Paper-Titel als Topic-Quelle ----------
_ARXIV_API = "http://export.arxiv.org/api/query"
# arxiv-Kategorie (astro-ph, astro-ph.CO, cs.AI) vs. freier Suchbegriff.
_ARXIV_CAT_RE = re.compile(r"^[a-z]+(-[a-z]+)?(\.[A-Za-z]{2,})?$")


def _fetch_arxiv_entries(feed: str, limit: int = 8) -> list[dict]:
    """Neueste arxiv-Paper zu einer Kategorie ('astro-ph') oder einem Suchbegriff,
    je {title, url} (url = abs-Seite, fuer ingest.from_source). Keyless, [] bei Fehler."""
    feed = (feed or "").strip()
    if not feed:
        return []
    field = "cat" if _ARXIV_CAT_RE.match(feed) else "all"
    params = {"search_query": f"{field}:{feed}", "sortBy": "submittedDate",
              "sortOrder": "descending", "max_results": str(limit)}
    r = httpx.get(_ARXIV_API, params=params, timeout=20, follow_redirects=True)
    r.raise_for_status()
    out: list[dict] = []
    # Pro <entry> Titel + <id> (= http://arxiv.org/abs/…). Feed-Titel liegt ausserhalb
    # <entry> und bleibt damit draussen.
    for block in re.findall(r"<entry>(.*?)</entry>", r.text, re.DOTALL):
        tm = re.search(r"<title>(.*?)</title>", block, re.DOTALL)
        im = re.search(r"<id>(.*?)</id>", block, re.DOTALL)
        if not tm:
            continue
        title = html.unescape(re.sub(r"\s+", " ", tm.group(1))).strip()
        url = html.unescape(im.group(1)).strip() if im else ""
        if title:
            out.append({"title": title, "url": url})
        if len(out) >= limit:
            break
    return out


def _fetch_arxiv(feed: str, limit: int = 8) -> list[str]:
    """Nur die Titel der neuesten arxiv-Paper (Grounding fuer die Ideen-Stufe)."""
    return [e["title"] for e in _fetch_arxiv_entries(feed, limit)]


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


def generate(niche: str, count: int = 5, brand_block: str | None = None,
             avoid: list[str] | None = None,
             paper_feeds: list[str] | None = None,
             news_feeds: list[str] | None = None) -> list[dict]:
    # Kuratierte Science-Feeds (per-Channel, on-topic) zuerst, dann generische News-Suche.
    sci_heads: list[str] = []
    if news_feeds:
        try:
            sci_heads = _fetch_rss_titles(news_feeds)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"science feeds fetch failed: {e}")
    try:
        headlines = _fetch_trends(niche)
    except Exception as e:
        logger.warning(f"trend fetch failed for '{niche}': {e}")
        headlines = []
    combined = sci_heads + headlines
    hl_text = ("\n".join(f"- {h}" for h in combined)
               if combined else "(keine Live-Trends verfuegbar — nutze allgemeines Wissen)")
    # Paper-Titel als zusaetzliche, von News unabhaengige Topic-Quelle -> mehr
    # Themen-Varianz + frische Forschungs-Winkel. Opt-in pro Channel via paper_feeds.
    papers: list[str] = []
    for feed in (paper_feeds or []):
        try:
            papers += _fetch_arxiv(feed)
        except Exception as e:
            logger.warning(f"arxiv fetch failed for '{feed}': {e}")
    if papers:
        hl_text += ("\n\nRecent research papers (fresh angles straight from the source — "
                    "turn ONE into a viewer-friendly mind-bender, never copy the jargon):\n"
                    + "\n".join(f"- {p}" for p in papers[:10]))
    # brand_block None -> globaler Block (Single-Channel/Tests); Caller reicht den
    # pro-Channel-Block (brand.prompt_block(channel_id)) durch.
    bb = brand.prompt_block() if brand_block is None else brand_block
    # Dedup-Block: schon produzierte Topics -> LLM soll NICHT wiederholen. Verhindert,
    # dass derselbe Trend-Headline tagein-tagaus dasselbe Thema erzeugt.
    avoid_text = ""
    if avoid:
        joined = "\n".join(f"- {t}" for t in avoid if t)
        if joined:
            avoid_text = ("\nAlready covered (do NOT repeat these topics or near-duplicates "
                          "— produce clearly different subjects/angles):\n" + joined + "\n")
    from backend.pipeline import research
    rb = research.prompt_block(niche)
    raw = _llm(PROMPT.format(today=_today(), niche=niche, count=count, headlines=hl_text,
                             brand=f"\n{bb}\n" if bb else "",
                             research=f"\n{rb}\n" if rb else "",
                             avoid=avoid_text))
    m = re.search(r"\[.*\]", raw, re.DOTALL)
    if not m:
        raise ValueError(f"no JSON array in LLM output: {raw[:200]}")
    return json.loads(m.group(0))

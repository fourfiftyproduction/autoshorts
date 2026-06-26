"""Plattform-Research VOR der Ideen-Stufe: Was funktioniert JETZT bei aehnlichen Accounts.

Quellen (alle fail-soft — fehlende Quelle bricht nie die Pipeline):
- youtube:   Suchergebnis-Scrape (ytInitialData, kein Key). Filter: letzter Monat,
             <4 min. Wir filtern auf Shorts-Laenge (<=75s), parsen Views + Alter,
             ranken nach Views/Tag -> Outlier = was gerade ueberperformt.
- tiktok:    Creative Center "Popular Hashtags" via Playwright (Session aus
             secrets/browser_tiktok, Seite ist auch ohne Login lesbar).
- instagram: Hashtag-Top-Posts via Playwright-Session (best-effort).

Ein LLM-Call verdichtet alles zu einem kompakten Prompt-Block (Titel-Formeln,
Outlier-Topics, Hook-Muster, Hashtags), der in ideas/virality/script/publishmeta
injiziert wird. Ergebnis wird 6h gecacht (data/research_cache.json).
"""
import json
import re
import time
from datetime import datetime, timezone

import httpx
from loguru import logger

from backend.settings import DATA_DIR

CACHE_FILE = DATA_DIR / "research_cache.json"
CACHE_TTL_S = 6 * 3600
_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
       "Accept-Language": "en-US,en;q=0.9"}
_MIN_VIEWS = 10_000

QUERY_PROMPT = """Niche: "{niche}"
Give 4 YouTube search queries to find VIRAL Shorts from similar faceless channels
in this niche. Write them how casual viewers type, punchy not academic
(e.g. "mind blowing science", "AI just did this"). 2-4 words each, no hashtags.
Return ONLY JSON: ["query1", "query2", "query3", "query4"]"""

SYNTH_PROMPT = """You are a short-form content strategist. Below: raw research on what
is performing RIGHT NOW in the niche "{niche}" across platforms.

TOP-PERFORMING YOUTUBE SHORTS (last month, ranked by views/day):
{yt_block}

TRENDING TIKTOK HASHTAGS (this week):
{tt_block}

INSTAGRAM SIGNALS:
{ig_block}

Distill what actually works. Return ONLY JSON:
{{"outlier_topics": ["3-6 concrete topic angles that overperform right now"],
  "title_formulas": ["3-5 reusable title patterns seen in winners, with X/Y placeholders"],
  "hook_patterns": ["3-5 opening-line patterns that stop the scroll in this niche"],
  "format_patterns": ["3-5 winning VIDEO formats/structures in this niche (e.g. 'one-animal narrative arc', 'depth-escalation list', 'second-person bias reveal')"],
  "hashtags": ["6-10 hashtags worth riding now (no # prefix)"],
  "summary": "2-3 sentences: what the algorithm is rewarding in this niche right now"}}"""


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


def _json_in(raw: str, kind: str = "object"):
    pat = r"\[.*\]" if kind == "array" else r"\{.*\}"
    m = re.search(pat, raw, re.DOTALL)
    if not m:
        raise ValueError(f"no JSON {kind} in LLM output: {raw[:160]}")
    return json.loads(m.group(0))


# ---------- YouTube ----------
_ACC_RE = re.compile(r"^(?P<title>.+), (?P<views>[\d.,]+(?:\s+\w+)?) views? - play Short$")
_MULT = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000,
         "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def _parse_views(txt: str) -> int:
    """'5 million' / '148 thousand' / '1,234' -> int."""
    m = re.match(r"([\d.,]+)\s*(\w+)?", (txt or "").strip().lower())
    if not m:
        return 0
    num = float(m.group(1).replace(",", ""))
    return int(num * _MULT.get((m.group(2) or "").strip(), 1))


def _yt_search(query: str) -> list[dict]:
    """Shorts aus der normalen Suche (shortsLockupViewModel, kein API-Key)."""
    r = httpx.get("https://www.youtube.com/results",
                  params={"search_query": query},
                  headers=_UA, timeout=30, follow_redirects=True)
    r.raise_for_status()
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", r.text)
    if not m:
        raise ValueError("ytInitialData not found")
    blob = m.group(1)
    out = []
    for acc in re.findall(r'"accessibilityText":\s*"((?:[^"\\]|\\.)*)"', blob):
        acc = acc.encode().decode("unicode_escape", errors="ignore")
        mm = _ACC_RE.match(acc.strip())
        if mm:
            out.append({"title": mm.group("title").strip(),
                        "views": _parse_views(mm.group("views"))})
    return out


def youtube_shorts(niche: str, queries: list[str] | None = None, top: int = 15) -> list[dict]:
    """Top-performende Shorts aehnlicher Kanaele, gerankt nach Views."""
    if not queries:
        try:
            queries = [str(q) for q in _json_in(_llm(QUERY_PROMPT.format(niche=niche)),
                                                "array")][:4]
        except Exception as e:
            logger.warning(f"research query-gen failed, fallback to niche: {e}")
            queries = [niche]
    seen, allvids = set(), []
    for q in queries:
        try:
            for v in _yt_search(q):
                key = v["title"].lower()
                if key not in seen:
                    seen.add(key)
                    allvids.append(v)
        except Exception as e:
            logger.warning(f"yt research query '{q}' failed: {e}")
    pool = [v for v in allvids if v["views"] >= _MIN_VIEWS]
    return sorted(pool, key=lambda v: v["views"], reverse=True)[:top]


# ---------- TikTok (Playwright, fail-soft) ----------
def tiktok_hashtags(limit: int = 15, timeout_ms: int = 45000) -> list[str]:
    """Trending Hashtags aus dem Creative Center (oeffentliche Seite)."""
    from backend.publishers.browser import open_profile
    url = ("https://ads.tiktok.com/business/creativecenter/inspiration/"
           "popular/hashtag/pc/en")
    pw = ctx = None
    try:
        pw, ctx = open_profile("tiktok", headless=True)
        page = ctx.new_page()
        page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")
        page.wait_for_timeout(6000)
        texts = page.eval_on_selector_all(
            "a[href*='hashtag/pc'] span, [class*='titleText'], [class*='CardPc_titleText']",
            "els => els.map(e => e.textContent)")
        tags = []
        for t in texts or []:
            t = (t or "").strip().lstrip("#")
            if t and re.fullmatch(r"[\w\d]+", t) and t.lower() not in [x.lower() for x in tags]:
                tags.append(t)
        return tags[:limit]
    finally:
        try:
            if ctx:
                ctx.close()
            if pw:
                pw.stop()
        except Exception:
            pass


# ---------- Instagram (Playwright-Session, best-effort) ----------
def instagram_signals(niche_tag: str, limit: int = 8, timeout_ms: int = 45000) -> list[str]:
    """Sichtbare Top-Reel-Hinweise von der Hashtag-Seite. Leer bei Wall/Fehler."""
    from backend.publishers.browser import open_profile
    tag = re.sub(r"[^a-z0-9]", "", niche_tag.lower()) or "reels"
    pw = ctx = None
    try:
        pw, ctx = open_profile("instagram", headless=True)
        page = ctx.new_page()
        page.goto(f"https://www.instagram.com/explore/tags/{tag}/",
                  timeout=timeout_ms, wait_until="domcontentloaded")
        page.wait_for_timeout(6000)
        alts = page.eval_on_selector_all(
            "main img[alt]", "els => els.map(e => e.getAttribute('alt'))")
        out = []
        for a in alts or []:
            a = (a or "").strip()
            if len(a) > 30:  # echte Caption-Beschreibungen, keine UI-Icons
                out.append(a[:160])
        return out[:limit]
    finally:
        try:
            if ctx:
                ctx.close()
            if pw:
                pw.stop()
        except Exception:
            pass


# ---------- Synthese + Cache ----------
def _load_cache(niche: str) -> dict | None:
    try:
        c = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        e = (c.get("niches") or {}).get(niche)
        if e and time.time() - e.get("ts", 0) < CACHE_TTL_S:
            return e["result"]
    except (OSError, ValueError, KeyError):
        pass
    return None


def _save_cache(niche: str, result: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        c = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if "niches" not in c:
            c = {"niches": {}}
    except (OSError, ValueError):
        c = {"niches": {}}
    c["niches"][niche] = {"ts": time.time(),
                          "date": datetime.now(timezone.utc).isoformat(), "result": result}
    CACHE_FILE.write_text(json.dumps(c, indent=2), encoding="utf-8")


def run(niche: str, use_cache: bool = True) -> dict:
    """Voll-Research. Gibt {patterns: {...}, yt_top: [...], prompt_block: str}."""
    if use_cache:
        cached = _load_cache(niche)
        if cached:
            logger.info("research: cache hit")
            return cached

    yt = youtube_shorts(niche)
    logger.info(f"research: {len(yt)} yt winners")
    try:
        tt = tiktok_hashtags()
    except Exception as e:
        logger.warning(f"research tiktok failed: {e}")
        tt = []
    logger.info(f"research: {len(tt)} tiktok hashtags")
    first_word = (niche.split() or ["reels"])[0]
    try:
        ig = instagram_signals(first_word)
    except Exception as e:
        logger.warning(f"research instagram failed: {e}")
        ig = []
    logger.info(f"research: {len(ig)} ig signals")

    yt_block = "\n".join(
        f"- \"{v['title']}\" — {v['views']:,} views" for v in yt) or "(none found)"
    tt_block = ", ".join(f"#{t}" for t in tt) or "(unavailable)"
    ig_block = "\n".join(f"- {s}" for s in ig) or "(unavailable)"

    try:
        patterns = _json_in(_llm(SYNTH_PROMPT.format(
            niche=niche, yt_block=yt_block, tt_block=tt_block, ig_block=ig_block)))
    except Exception as e:
        logger.warning(f"research synthesis failed: {e}")
        patterns = {}

    result = {"patterns": patterns, "yt_top": yt[:8],
              "tiktok_hashtags": tt, "prompt_block": _format_block(patterns, yt)}
    if result["prompt_block"]:
        _save_cache(niche, result)
    return result


def _format_block(p: dict, yt: list[dict]) -> str:
    if not p and not yt:
        return ""
    lines = ["PLATFORM RESEARCH (what is winning in this niche RIGHT NOW — imitate "
             "the patterns, never copy titles):"]
    if p.get("summary"):
        lines.append(f"Algorithm reward signal: {p['summary']}")
    if p.get("outlier_topics"):
        lines.append("Overperforming angles: " + " | ".join(p["outlier_topics"][:6]))
    if p.get("title_formulas"):
        lines.append("Winning title formulas: " + " | ".join(p["title_formulas"][:5]))
    if p.get("hook_patterns"):
        lines.append("Proven hooks: " + " | ".join(p["hook_patterns"][:5]))
    if p.get("format_patterns"):
        lines.append("Winning formats: " + " | ".join(p["format_patterns"][:5]))
    if p.get("hashtags"):
        lines.append("Ride these hashtags: " + " ".join(f"#{h.lstrip('#')}"
                                                        for h in p["hashtags"][:10]))
    if yt:
        ex = "; ".join(f"\"{v['title']}\" ({v['views']:,} views)" for v in yt[:4])
        lines.append(f"Reference winners: {ex}")
    return "\n".join(lines)


def prompt_block(niche: str) -> str:
    """Cache-bewusster Einzeiler fuer andere Pipeline-Stufen. '' bei Total-Failure."""
    from backend import settings as cfg
    if not cfg.load_settings().get("research_enabled", True):
        return ""
    try:
        return run(niche).get("prompt_block", "")
    except Exception as e:
        logger.warning(f"research unavailable: {e}")
        return ""

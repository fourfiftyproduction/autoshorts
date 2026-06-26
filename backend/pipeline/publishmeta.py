import json
import re

from backend.pipeline import brand


PROMPT = """Create platform-optimized publish metadata for this short video.
Topic: {topic}
Script: {script}
{brand}{research}
Rules per platform:
- youtube: title max 90 chars incl. #shorts — searchable AND scroll-stopping: lead
  with the concrete fact/number and phrase it the way people would actually search
  it (use a winning title formula from the research above if given; curiosity gap
  or concrete claim, never clickbait-lie). Caption: open with the single key fact
  as a self-contained sentence (so it reads well when surfaced in search/feeds),
  then 1 value sentence, 3-5 hashtags
- tiktok: no title, caption max 150 chars with hook question, 4-6 hashtags incl #fyp
- instagram: no title, caption with line breaks + CTA, 5-8 hashtags incl #reels
- End the YouTube and Instagram captions with ONE short engagement question that
  invites a comment (early comments drive reach); for TikTok let the hook question
  do that job within the 150-char limit. Keep questions specific to the topic, not generic.
- Prefer hashtags that are trending per research, mixed with 1-2 niche-specific ones.

Return ONLY JSON:
{{"youtube": {{"title": "...", "caption": "...", "hashtags": ["..."]}},
  "tiktok": {{"title": "", "caption": "...", "hashtags": ["..."]}},
  "instagram": {{"title": "", "caption": "...", "hashtags": ["..."]}}}}"""


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


# AI-Transparenz: jedes Video hat synthetische Narration (TTS); Visuals teils generativ.
_AI_DISCLOSURE = "AI-generated narration; some visuals may be AI-generated."


def generate(topic: str, script: str, music_credit: str = "",
             channel_id: int | None = None, asset_credits: str = "") -> dict:
    bb = brand.prompt_block(channel_id)
    from backend.pipeline import research
    niche = brand.load(channel_id).get("niche", "")
    rb = research.prompt_block(niche) if niche else ""
    raw = _llm(PROMPT.format(topic=topic, script=script[:500],
                             brand=f"\n{bb}\n" if bb else "",
                             research=f"\n{rb}\n" if rb else ""))
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        raise ValueError(f"no JSON in LLM output: {raw[:200]}")
    meta = json.loads(m.group(0))
    # Quellenangaben ans Ende von YT/IG-Caption (TikTok: 150-Zeichen-Limit -> aussen vor).
    # Reihenfolge: Pflicht-Asset-Credits (Wikimedia CC BY, Emoji), Musik, dann AI-Hinweis.
    lines: list[str] = []
    if asset_credits:
        try:
            lines.extend(c for c in json.loads(asset_credits) if c)
        except (ValueError, TypeError):
            lines.append(asset_credits)
    if music_credit and "|" in music_credit:
        track, artist = music_credit.split("|", 1)
        lines.append(f'Music: "{track}" by {artist} (CC BY) — via Jamendo')
    lines.append(_AI_DISCLOSURE)
    block = "\n".join(lines)
    for plat in ("youtube", "instagram"):
        if plat not in meta:          # LLM koennte eine Plattform auslassen -> robust
            continue
        cap = meta.get(plat, {}).get("caption", "")
        meta[plat]["caption"] = f"{cap}\n\n{block}" if cap else block
    return meta

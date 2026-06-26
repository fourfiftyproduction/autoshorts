"""Virality-Scoring: rankt Ideen VOR dem Skripten, damit nur die staerksten rendern.

Ein einziger LLM-Call (Free-Key) scort alle Ideen nach einer Rubrik
(hook-strength, emotion, curiosity-gap, specificity) -> 0-100 + kurze Begruendung.
Ideen werden absteigend nach Score zurueckgegeben. Fehler/Parse-Miss -> Ideen
unveraendert (Score 0), Pipeline laeuft weiter.
"""
import json
import re

from loguru import logger



PROMPT = """You are a short-form virality judge. Score each idea 0-100 for its potential
to stop the scroll and get watched/shared. Rubric (weigh together):
- hook strength (does the angle grab in 1.5s?)
- emotion / tension (controversy, fear, surprise, awe, relatability)
- curiosity gap (does it demand resolution?)
- specificity (a concrete number or scale comparison beats a vague superlative)
- share / save trigger (does it make the viewer want to send it to someone or save it? awe and "wait, what?!" travel)
- pattern match with what is currently winning on the platforms (research below, if given)
Penalize generic evergreen filler.
{research}
Ideas (0-indexed):
{ideas}

Return ONLY a JSON array, one object per idea, same order:
[{{"index": 0, "score": 0-100, "reason": "max 12 words"}}]"""


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


def score(ideas: list[dict], niche: str = "") -> list[dict]:
    """Ideen mit virality_score + virality_reason annotieren, absteigend sortiert.
    `niche` gesetzt -> Plattform-Research fliesst in die Bewertung ein (gecacht)."""
    if not ideas:
        return ideas
    listing = "\n".join(f"{i}. {idea.get('topic', '')}" for i, idea in enumerate(ideas))
    rb = ""
    if niche:
        from backend.pipeline import research
        block = research.prompt_block(niche)
        rb = f"\n{block}\n" if block else ""
    try:
        raw = _llm(PROMPT.format(ideas=listing, research=rb))
        m = re.search(r"\[.*\]", raw, re.DOTALL)
        if not m:
            raise ValueError(f"no JSON array: {raw[:160]}")
        scored = json.loads(m.group(0))
        by_idx = {int(r["index"]): r for r in scored if "index" in r}
    except (ValueError, KeyError, TypeError, RuntimeError, json.JSONDecodeError) as e:
        logger.warning(f"virality scoring failed, leaving unscored: {e}")
        by_idx = {}

    for i, idea in enumerate(ideas):
        r = by_idx.get(i, {})
        idea["virality_score"] = int(r.get("score", 0) or 0)
        idea["virality_reason"] = str(r.get("reason", "")).strip()
    return sorted(ideas, key=lambda d: d["virality_score"], reverse=True)

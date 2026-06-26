"""LLM-Judges — die Checker-Seite des Maker/Checker-Splits der Loop-Engine.

Bewerten ein erzeugtes Artefakt gegen eine harte Rubrik und liefern
`Judgment(score, critique, dims)` zurueck an den Verifier. Bewusst eigener Prompt +
optional eigenes Modell (Setting `judge_llm_order`), damit der Checker nicht mit
demselben "Kopf" benotet wie der Maker -> weniger Verifier-Theater.

Parse-/LLM-Fehler werden NICHT hier abgefangen: der Verifier (`_run_check`) faengt sie
fail-soft ab und akzeptiert dann das Artefakt. So bleibt der Judge schlank.
"""
import json
import re

from backend import settings as cfg
from backend.loop.verifier import Judgment


SCRIPT_PROMPT = """You are a ruthless short-form retention editor judging a 9:16 vertical
voiceover script (spoken in ~30-50 seconds). Be harsh — most drafts deserve 60-75.
Reward only scripts that would genuinely stop the scroll and hold to the end.

SCRIPT:
\"\"\"{script}\"\"\"

Rate each dimension 0-100:
- hook: first sentence grabs in 1.5s, no greeting/intro, starts mid-tension
- retention: sentence 2 re-hooks; every sentence earns the next; no dead spots or filler
- specificity: at least one concrete number / scale comparison the viewer can picture
- payoff: the hook's exact question is ANSWERED (the real mechanism/why), peak-end lands,
  it does NOT end on a fresh open question
- cta: ends on a deliberate, natural spoken call-to-action as the last sentence
- human: plain spoken language, contractions; NO banned AI words (delve, dive into,
  game-changer, unleash, revolutionize, "imagine a world"); no rhetorical triads

Return ONLY JSON:
{{"score": <overall 0-100>, "dims": {{"hook":0-100,"retention":0-100,"specificity":0-100,"payoff":0-100,"cta":0-100,"human":0-100}}, "critique": "<=30 words: the single most important fix for the next rewrite"}}"""


def _llm(prompt: str) -> str:
    """Judge-Call ueber den zentralen Router, optional mit eigener Provider-Reihenfolge."""
    from backend.llm import generate
    order = cfg.load_settings().get("judge_llm_order") or None
    return generate(prompt, order=order)


def _parse(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        raise ValueError(f"judge returned no JSON: {raw[:160]}")
    return json.loads(m.group(0))


def judge_script(script_text: str) -> Judgment:
    """Skript bewerten -> Judgment(score, critique, dims). Raist bei kaputtem LLM/JSON
    (der Verifier faengt das fail-soft ab)."""
    data = _parse(_llm(SCRIPT_PROMPT.format(script=script_text)))
    score = float(data.get("score", 0) or 0)
    dims = {str(k): int(v) for k, v in (data.get("dims") or {}).items()
            if isinstance(v, (int, float))}
    critique = str(data.get("critique", "")).strip()
    return Judgment(score=max(0.0, min(100.0, score)), critique=critique, dims=dims, ok=True)

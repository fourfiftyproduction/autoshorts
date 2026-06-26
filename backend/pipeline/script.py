import json
import re

from backend import settings as cfg
from backend.loop import state
from backend.models import State, VideoItem
from backend.pipeline import brand, freshness


HOOK_STYLES = {
    "pattern_interrupt": "Start with a shocking/unexpected statement that breaks scrolling.",
    "curiosity_gap": "Start with an incomplete statement that demands resolution (e.g. 'Most people get this wrong...').",
    "direct_address": "Start by speaking to the viewer's specific situation ('If you ever...').",
}

_DEFAULT_VISUAL_GUIDE = (
    '- Space/cosmos channel: real photographable subjects are planets, the sun/moon, '
    'galaxies, nebulae, star fields, Earth from space (routed to real NASA imagery). '
    'Black holes, neutron stars, event horizons, wormholes, quasars and the big bang '
    'have NO real photo (only diagrams) — keep those "generative".\n'
    '- For the final CTA scene use a sweeping cosmic/nebula visual so it flows into '
    'the branded outro card.'
)

PROMPT = """You write scripts for viral 9:16 short videos (30-50 seconds spoken).
Topic: {topic}
Hook style: {hook_hint}
{brand}{research}{freshness}
Retention structure (proven faceless-channel format — follow exactly):
1. HOOK (first sentence, max 12 words): grabs in 1.5s. No greeting, no intro,
   start mid-tension. The first scene's visual must itself be arresting (a visual
   hook) so the picture, the spoken words, and the on-screen caption all land a
   hook in the first second (the 3-second rule).
2. RE-HOOK (second sentence): raise the stakes or sharpen the curiosity gap so
   viewers survive the 3-second drop-off.
3. BODY: one concrete fact/claim per sentence, each sentence earns the next.
   Anchor the awe in at least one specific number or scale comparison the viewer
   can picture (e.g. "1.3 million Earths fit inside the Sun", "light still takes
   100,000 years to cross it") — a concrete number beats a vague "huge"/"massive"
   and is what gets screenshotted and shared.
   CLOSE THE LOOP: the exact question or promise the hook raises MUST be actually
   answered here — give the real mechanism / cause / "because…", not just a louder
   restatement of how amazing it is. The viewer should leave understanding WHY,
   not with the same question they started with. If the honest answer is "science
   doesn't fully know yet", say what we DO know and what specifically is unknown —
   never tease a mystery and then just drop it.
4. PAYOFF: resolve the hook in one punchy line — the "so what" that lands the awe,
   building on the explanation the body just gave (not a new claim left hanging).
   Make this the emotional peak (the single most jaw-dropping beat); viewers judge
   the whole video by its peak and its ending. Do not end on a fresh open question.
5. CTA (final sentence, MANDATORY, max 8 words): a natural spoken call-to-action
   with a value promise tied to the channel, so the video ends deliberately
   instead of trailing off. Use a fresh phrasing each time, e.g.
   "Follow for a new mind-bender every day." / "Follow — the universe gets weirder."
   It must be the LAST sentence of the script AND its own final scene.

Language rules (sound human, not AI):
- Plain spoken language. Short sentences. Contractions.
- BANNED words/phrases: "delve", "dive into", "game-changer", "revolutionize",
  "unleash", "in today's video", "let's explore", "imagine a world",
  rhetorical triads ("faster, better, stronger").
- No scene directions, no emojis, no markdown inside the script text.
- 60-110 words total.

Subject lock (read first — this is what keeps the visuals on-topic):
- "subject": the ONE concrete recurring thing this whole video is about, 1-4 words
  (e.g. "mantis shrimp", "Venus", "the amygdala"). Pick the literal subject, never a
  category ("survival", "the deep") and never a more famous relative.
- EVERY scene shows THIS subject. Even when a caption is abstract or names no subject
  ("so fast it...", "survival tricks", "the shock"), the visual is still the subject
  doing/experiencing that — NOT a generic stand-in. A scene must never drift to a
  different, more famous, or unrelated creature/object/place than the subject.

Scenes:
- Split into 7-9 scenes (fast cuts ~3s each = better retention; keep sentences
  short so each scene is one beat). For each scene give:
  - "shot": a vivid, specific description of THIS scene's moment — it MUST feature the
    video's subject and say exactly what the subject is doing (used to generate imagery).
  - "query": a SHORT 2-4 word stock-footage search query that ALWAYS contains the
    subject plus at most one plain descriptor (e.g. "mantis shrimp", "mantis shrimp claw").
    No cinematic, action or emotion words. Never a bare generic word ("survival",
    "underwater", "fast") and never a more famous or iconic relative (for Venus
    search "Venus", never "Saturn"; for a robin search "robin", never "eagle").
  - "source": "stock" ONLY when ordinary stock libraries reliably have this EXACT
    subject as a calm, static shot (a recognisable animal, planet, habitat, face).
    Choose "generative" whenever the scene shows a SPECIFIC ACTION, motion, impact,
    transformation or rare moment (a strike, a shockwave, prey being hit, a lure
    glowing, spinning, exploding) — stock almost never has that exact moment, so a
    generated image matches the spoken words far better than a generic clip. Also
    "generative" for impossible / surreal / abstract / diagram-only subjects.
{visual_guide}{format_line}

Keyword popups (one extra visual beat per scene, optional):
- For AT MOST one scene in three, add a "popup": the single strongest concrete
  or symbolic word in that scene's spoken text. Most scenes have NO popup.
- "word" MUST appear verbatim in that scene's "text".
- "kind":"emoji" for abstract/symbolic words (give the actual emoji in "value",
  e.g. "🤯","🔥","🌀"); "kind":"photo" for concrete depictable nouns (give a
  SIMPLE noun query in "value" naming the exact subject spoken, e.g. "comet").
- Do NOT put emojis anywhere in the spoken "script" text — popups only.

Return ONLY JSON:
{{"subject": "...", "script": "...", "scenes": [{{"text": "...", "shot": "...", "query": "...", "source": "stock|generative", "popup": {{"word": "...", "kind": "emoji|photo", "value": "..."}}}}], "music_mood": "1-3 words, e.g. epic cinematic | dark tense | dreamy ambient"}}
"""


def _llm(prompt: str) -> str:
    from backend.llm import generate
    return generate(prompt)


def _parse_json(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if not m:
        raise ValueError(f"LLM returned no JSON: {raw[:200]}")
    return json.loads(m.group(0))


_MOOD_MAP = [
    (("black hole", "supernova", "neutron", "collapse", "danger", "death"), "dark cinematic tense"),
    (("nebula", "dream", "beauty", "wonder", "aurora", "glow"), "dreamy ambient"),
    (("scale", "vast", "universe", "galaxy", "infinite", "billions"), "epic cinematic"),
    (("speed", "spin", "fast", "explosion", "energy"), "driving energetic"),
]


def _mood_from_topic(topic: str) -> str:
    t = (topic or "").lower()
    for keys, mood in _MOOD_MAP:
        if any(k in t for k in keys):
            return mood
    return "epic cinematic space"   # Brand-Default


def _ground_scenes(scenes: list, subject: str) -> list:
    """Deterministischer Subject-Lock gegen Asset-Drift: jede Szene MUSS das
    Video-Subjekt tragen. Driftet die LLM-Query auf ein generisches/fremdes Wort
    (z.B. Caption 'survival tricks' -> Query 'survival' -> Stock liefert eine
    fremde Kreatur), wird die Query auf das Subjekt zurueckgesetzt und das Subjekt
    in den flux-'shot' gezogen. Die LETZTE Szene (CTA) wird ausgenommen — sie soll
    bewusst eine weite Marken-/Natur-Vista sein, kein Subjekt-Close-up."""
    subj = (subject or "").strip()
    if not subj or len(scenes) < 2:
        return scenes
    sl = subj.lower()
    for sc in scenes[:-1]:   # CTA-Szene (letzte) bewusst auslassen
        q = (sc.get("query") or "").strip()
        if sl not in q.lower():
            sc["query"] = subj   # Drift-Backstop: Subjekt-only statt Fremdmotiv
        shot = (sc.get("shot") or "").strip()
        if sl not in shot.lower():
            sc["shot"] = f"{subj}, {shot}" if shot else subj
    return scenes


def _generate_script(item: VideoItem, base_prompt: str) -> dict:
    """Skript+Storyboard erzeugen.

    Mit aktivem Verifier (Setting `loop_script_judge` + `script_max_iters`>1) laeuft eine
    Maker/Checker-Schleife: erzeuge -> bewerte (judges.judge_script) -> bei zu niedrigem
    Score mit der Kritik neu erzeugen, bis die Latte (`script_quality_bar`) erreicht oder
    das Budget erschoepft ist; das hoechstbewertete Skript gewinnt. Run-Log ->
    item.loop_log_json. Sonst (Default) ein einziger Lauf wie bisher. Komplett fail-soft —
    kaputter Judge => das aktuelle Skript wird akzeptiert."""
    s = cfg.load_settings()
    if not (s.get("loop_script_judge") and int(s.get("script_max_iters", 2) or 2) > 1):
        return _parse_json(_llm(base_prompt))

    from backend.loop import verifier
    from backend.pipeline import judges

    def make(critique):
        p = base_prompt
        if critique:
            p = (base_prompt + "\n\nYOUR PREVIOUS DRAFT WAS REJECTED. Most important fix: "
                 + critique + "\nRewrite the ENTIRE script and scenes; return the full JSON again.")
        return _parse_json(_llm(p))

    def check(data):
        return judges.judge_script((data.get("script") or "").strip())

    data, runlog = verifier.refine(
        make, check, stage="script",
        bar=float(s.get("script_quality_bar", 72) or 72),
        max_iters=int(s.get("script_max_iters", 2) or 2))
    try:
        item.loop_log_json = json.dumps(runlog.to_dict())
    except (TypeError, ValueError):
        pass
    return data


def run(item: VideoItem) -> str:
    hook = HOOK_STYLES.get(item.hook_format) or HOOK_STYLES["curiosity_gap"]
    mode = cfg.load_settings().get("script_freshness", "rss")
    block = freshness.context(item.topic, mode)
    fresh = f"\n{block}\n" if block else ""
    bb = brand.prompt_block(item.channel_id)
    lessons = state.prompt_block(item.channel_id)   # Loop-STATE (inert ohne loop_state_inject)
    combined = "\n\n".join(x for x in (bb, lessons) if x)
    brand_block = f"\n{combined}\n" if combined else ""
    from backend.pipeline import research
    channel_brand = brand.load(item.channel_id)
    niche = channel_brand.get("niche", "")
    rb = research.prompt_block(niche) if niche else ""
    visual_guide = channel_brand.get("visual_guide") or _DEFAULT_VISUAL_GUIDE
    format_guide = channel_brand.get("format_guide") or ""
    format_line = f"\nFormat: {format_guide}" if format_guide else ""
    base_prompt = PROMPT.format(topic=item.topic, hook_hint=hook,
                                brand=brand_block, freshness=fresh,
                                research=f"\n{rb}\n" if rb else "",
                                visual_guide=visual_guide,
                                format_line=format_line)
    data = _generate_script(item, base_prompt)
    item.script = data["script"].strip()
    scenes = _ground_scenes(data["scenes"], data.get("subject", ""))
    item.storyboard_json = json.dumps(scenes)
    item.music_mood = (data.get("music_mood") or "").strip() or _mood_from_topic(item.topic)
    return State.SCRIPTED

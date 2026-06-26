"""STATE-Rueckgrat der Loop-Engine: per-Kanal Lern-Gedaechtnis.

Destillierte Lehren aus der eigenen Performance (vom `analyst` geschrieben), die in die
Generierungs-Prompts (ideas/script) injiziert werden -> der Kanal kippt mit der Zeit
Richtung dessen, was bei IHM funktioniert. Bewusst klein gehalten (gedeckelte Listen +
Notes), damit der Prompt-Block kompakt bleibt. Komplett fail-soft.
"""
import json
from datetime import datetime, timezone

from loguru import logger

_LIST_KEYS = ("winning_hooks", "winning_topics", "title_patterns", "avoid")
_MAX_ITEMS = 6          # Eintraege je Liste
_MAX_ITEM_LEN = 120     # Zeichen je Eintrag
_MAX_NOTES = 600        # Zeichen Freitext-Notes


def _clamp(lessons: dict) -> dict:
    """Lehren auf eine kompakte, prompt-taugliche Groesse beschneiden."""
    out: dict = {}
    for k in _LIST_KEYS:
        vals = lessons.get(k) or []
        if isinstance(vals, str):
            vals = [vals]
        clean = []
        for v in vals:
            v = str(v).strip()
            if v:
                clean.append(v[:_MAX_ITEM_LEN])
            if len(clean) >= _MAX_ITEMS:
                break
        if clean:
            out[k] = clean
    notes = str(lessons.get("notes") or "").strip()
    if notes:
        out["notes"] = notes[:_MAX_NOTES]
    if lessons.get("n_videos"):
        try:
            out["n_videos"] = int(lessons["n_videos"])
        except (TypeError, ValueError):
            pass
    return out


def get_lessons(channel_id: int) -> dict:
    """Gespeicherte Lehren des Kanals (oder {} wenn keine / Fehler)."""
    from backend.db import get_session
    from backend.models import ChannelMemory
    try:
        with get_session() as s:
            row = s.get(ChannelMemory, channel_id)
            if not row or not row.lessons_json:
                return {}
            return json.loads(row.lessons_json)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"state.get_lessons({channel_id}) failed: {e}")
        return {}


def update_lessons(channel_id: int, lessons: dict) -> dict:
    """Lehren (geclamped) fuer den Kanal speichern (Upsert). Gibt das Gespeicherte zurueck."""
    from backend.db import get_session
    from backend.models import ChannelMemory
    clamped = _clamp(lessons or {})
    clamped["updated_at"] = datetime.now(timezone.utc).isoformat()
    with get_session() as s:
        row = s.get(ChannelMemory, channel_id)
        if row is None:
            row = ChannelMemory(channel_id=channel_id)
        row.lessons_json = json.dumps(clamped, ensure_ascii=False)
        row.updated_at = datetime.now(timezone.utc)
        s.add(row)
        s.commit()
    return clamped


def prompt_block(channel_id: int | None = None) -> str:
    """Kompakter Lehren-Block fuer LLM-Prompts. Leerer String wenn deaktiviert
    (Setting `loop_state_inject`) oder keine Lehren -> Aufrufer koennen ihn bedingungslos
    einbauen, er ist im Default inert (und liest die DB dann gar nicht erst)."""
    if channel_id is None:
        return ""
    from backend import settings as cfg
    if not cfg.load_settings().get("loop_state_inject"):
        return ""
    lessons = get_lessons(channel_id)
    if not lessons:
        return ""
    lines = []
    if lessons.get("winning_hooks"):
        lines.append("- Hooks that retained best: " + "; ".join(lessons["winning_hooks"]))
    if lessons.get("winning_topics"):
        lines.append("- Topics/angles that performed: " + "; ".join(lessons["winning_topics"]))
    if lessons.get("title_patterns"):
        lines.append("- Title patterns that earned clicks: " + "; ".join(lessons["title_patterns"]))
    if lessons.get("avoid"):
        lines.append("- Underperformed — avoid: " + "; ".join(lessons["avoid"]))
    if lessons.get("notes"):
        lines.append("- Notes: " + lessons["notes"])
    if not lines:
        return ""
    return ("LEARNED FROM THIS CHANNEL'S OWN ANALYTICS (lean into what works, avoid what "
            "doesn't — never at the cost of accuracy or brand):\n" + "\n".join(lines))

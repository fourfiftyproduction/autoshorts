"""Marken-Profil -> kompakter Prompt-Block fuer ideas/script/publishmeta.

Haelt alle Stufen on-brand: gleiche Niche, Zielgruppe, Persona/Stimme. Profil
liegt in settings.json unter "brand"; leer/teilweise leer ist erlaubt (Block
faellt dann entsprechend kuerzer aus oder leer).
"""
from backend import settings as cfg


def load(channel_id: int | None = None) -> dict:
    """Brand-/Channel-Profil. Ohne `channel_id`: globaler settings.json-"brand"-Block
    (Single-Channel-/Test-Verhalten). Mit `channel_id`: das gemergte Channel.config()."""
    if channel_id is not None:
        from backend.db import get_session
        from backend.models import Channel
        with get_session() as s:
            ch = s.get(Channel, channel_id)
            if ch:
                return ch.config()
    return cfg.load_settings().get("brand", {}) or {}


def prompt_block(channel_id: int | None = None) -> str:
    """Mehrzeiliger Brand-Kontext fuer LLM-Prompts. Leerer String wenn kein Profil."""
    b = load(channel_id)
    lines = []
    if b.get("name"):
        head = b["name"]
        if b.get("handle"):
            head += f" ({b['handle']})"
        if b.get("tagline"):
            head += f" — {b['tagline']}"
        lines.append(f"Brand: {head}")
    if b.get("niche"):
        lines.append(f"Niche: {b['niche']}")
    if b.get("audience"):
        lines.append(f"Audience: {b['audience']}")
    if b.get("persona"):
        lines.append(f"Voice/persona: {b['persona']}")
    if not lines:
        return ""
    return "BRAND PROFILE (stay strictly on-brand — consistent niche, audience, voice):\n" + "\n".join(lines)

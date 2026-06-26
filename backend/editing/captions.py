"""Kinetische Wort-fuer-Wort-Captions als ASS (libass via ffmpeg subtitles-Filter).
Pro Wort ein Dialogue-Event: ganze Zeile sichtbar, aktives Wort gelb + pop."""

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, BorderStyle, Encoding
Style: Cap,{font},{fs},&H00FFFFFF,&H00000000,&H80000000,-1,4,2,2,60,60,{mv},1,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

DEFAULT_FONT = "Arial Black"
DEFAULT_HIGHLIGHT = "#8533B7"   # Brand-Purpur: Glow-Farbe des aktiven Worts (frueher Gelb-Fill)
BASE_OUTLINE = 4                # muss zum Outline-Wert in ASS_HEADER passen (Reset nach Glow-Wort)
GLOW_BORD = 7                   # Dicke des farbigen Glow-Rands am aktiven Wort
GLOW_BLUR = 12                  # Weichzeichnung des Glows (\blur)
POP_MS = 120                    # Dauer des Pop-in (Skalierung 100% -> Ziel) in ms
POP_SCALE = 115                 # Ziel-Skalierung des aktiven Worts in Prozent


def _hex_to_ass(hex_rgb: str) -> str:
    """'#RRGGBB' (oder 'RRGGBB') -> ASS-Override '\\c&HBBGGRR&'. Fallback gelb bei Unfug."""
    h = (hex_rgb or "").lstrip("#").strip()
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        h = "FFFF00"
    rr, gg, bb = h[0:2], h[2:4], h[4:6]
    return rf"\c&H{bb.upper()}{gg.upper()}{rr.upper()}&"


def words_from_submaker(sub_maker) -> list:
    """SubMaker -> [(word, start_s, end_s)].

    Supports two SubMaker formats:
    - edge-tts 7.x: uses sub_maker.cues (list of Subtitle with timedelta start/end)
    - legacy: uses sub_maker.subs (list of str) and sub_maker.offset (list of 100ns tuples)
    """
    # edge-tts 7.x: cues attribute with Subtitle objects (timedelta-based)
    if hasattr(sub_maker, "cues") and sub_maker.cues:
        return [(cue.content, cue.start.total_seconds(), cue.end.total_seconds())
                for cue in sub_maker.cues]
    # legacy: subs + offset in 100 ns units
    subs = getattr(sub_maker, "subs", [])
    offset = getattr(sub_maker, "offset", [])
    return [(w, s / 1e7, e / 1e7) for w, (s, e) in zip(subs, offset)]


def group_words(words: list, max_words: int = 3) -> list:
    return [words[i:i + max_words] for i in range(0, len(words), max_words)]


def _sanitize(tok: str) -> str:
    return tok.replace("{", "").replace("}", "").replace("\\", "")


def _ts(sec: float) -> str:
    cs = max(0, int(round(sec * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def write_ass(words: list, out_path: str,
              play_res: tuple = (1080, 1920), max_words: int = 3,
              font: str | None = None, highlight: str | None = None) -> str:
    """font/highlight aus Brand-Profil (sonst Default Arial Black + gelb)."""
    w, h = play_res
    fs = int(h * 0.045)
    mv = int(h * 0.30)  # Baseline ~70% Hoehe -> mittlere Safe-Zone
    # Aktives Wort: weisser Fill + farbiger Glow (Outline-Farbe \3c + \blur) statt
    # frueher farbigem Fill -> lesbar auf hellem UND dunklem Footage. Glow-Farbe aus
    # caption_highlight (Brand-Purpur). Pop-in via \t (Skalierung beim Wort-Onset).
    glow = (_hex_to_ass(highlight) if highlight else _hex_to_ass(DEFAULT_HIGHLIGHT)).replace(r"\c", r"\3c")
    # Pop NUR vertikal (\fscy): \fscx wuerde die Glyph-Advance-Breite aendern und
    # libass die zentrierte Zeile pro aktivem Wort neu zentrieren -> Nachbarwoerter
    # springen horizontal (Jitter). \fscx bleibt konstant 100 -> Layout-Breite fix.
    on = (rf"{{\c&HFFFFFF&{glow}\bord{GLOW_BORD}\blur{GLOW_BLUR}"
          rf"\fscx100\fscy100\t(0,{POP_MS},\fscy{POP_SCALE})}}")
    off = rf"{{\c&HFFFFFF&\3c&H000000&\bord{BASE_OUTLINE}\blur0\fscx100\fscy100}}"
    # Globale Wort-Sequenz: jedes Event wird bis zum START des naechsten Worts
    # gehalten (statt bis zum eigenen Wort-Ende). So kacheln die Events lueckenlos
    # -> die Zeile bleibt in Sprechpausen sichtbar und blinkt nicht weg, und es
    # gibt keine ueberlappenden Events (kein doppeltes Rendern). Das letzte Wort
    # endet bei seinem eigenen Wort-Ende.
    lines = group_words(words, max_words)
    starts = [w[1] for line in lines for w in line]   # alle Wort-Starts in Reihenfolge
    k = 0
    events = []
    for line in lines:
        for active_idx, (word, start, end) in enumerate(line):
            nxt = starts[k + 1] if k + 1 < len(starts) else end
            ev_end = nxt if nxt > start else end       # Monotonie-Sicherung
            k += 1
            parts = []
            for i, (tok, _s, _e) in enumerate(line):
                clean = _sanitize(tok)
                if i == active_idx:
                    parts.append(f"{on}{clean.upper()}{off}")
                else:
                    parts.append(clean.upper())
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(ev_end)},Cap,,0,0,0,,"
                          + " ".join(parts))
    text = (ASS_HEADER.format(w=w, h=h, fs=fs, mv=mv, font=font or DEFAULT_FONT)
            + "\n".join(events) + "\n")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(text)
    return out_path

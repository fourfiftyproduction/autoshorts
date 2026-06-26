import random
from dataclasses import dataclass

# Virale Uebergaenge -> ffmpeg-xfade-Approximationen
XFADE_NAMES = {
    "whip_pan": "smoothleft",
    "whip_pan_r": "smoothright",
    "glitch": "pixelize",
    "flash": "fadewhite",
    "luma_wipe": "radial",
    "slice": "hlslice",
}

_WEIGHTS = {"whip_pan": 3, "whip_pan_r": 3, "glitch": 2,
            "flash": 2, "luma_wipe": 1, "slice": 1}
_DURATIONS = {"whip_pan": 0.25, "whip_pan_r": 0.25, "glitch": 0.2,
              "flash": 0.18, "luma_wipe": 0.35, "slice": 0.3}

# Laengste Transition -> Budget fuer xfade-Overlap, damit das Video die Voice
# voll abdeckt (jeder xfade kuerzt die Gesamtlaenge um seine duration).
MAX_DURATION = max(_DURATIONS.values())


@dataclass
class Transition:
    name: str
    xfade: str
    duration: float


def pick(seed=None) -> Transition:
    rng = random.Random(seed)
    name = rng.choices(list(_WEIGHTS), weights=list(_WEIGHTS.values()))[0]
    return Transition(name=name, xfade=XFADE_NAMES[name], duration=_DURATIONS[name])


def xfade_filter(t: Transition, offset: float, in_a: str, in_b: str, out: str) -> str:
    return (f"{in_a}{in_b}xfade=transition={t.xfade}"
            f":duration={t.duration}:offset={offset}{out}")

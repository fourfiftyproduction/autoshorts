"""Maker/Checker-Refine-Primitive — Kern der Loop-Engine.

`refine(make, check, ...)` verwandelt eine einmalige Generierung in eine Schleife:
erzeuge ein Artefakt → bewerte es → wenn es unter der Qualitaets-Latte liegt und noch
Budget da ist, erzeuge erneut MIT der Kritik des Checkers; sonst gib das bisher beste
Artefakt zurueck. Haelt einen `RunLog` (Versuche, Scores, Kritiken) fuer Observability.

Designprinzipien (siehe loop-engineering):
- **Budget** gegen Token-Burn/Endlosschleifen: `max_iters` deckelt die Maker-Aufrufe.
- **Best-of**: das hoechstbewertete Artefakt gewinnt, nicht zwingend das letzte.
- **Fail-soft**: scheitert der Checker (LLM/JSON kaputt), wird das aktuelle Artefakt
  akzeptiert — die Pipeline darf NIE an einem kaputten Judge haengenbleiben.
- **Maker-Fehler**: scheitert schon der erste Maker-Aufruf, raist `refine` (die Stufe
  ist echt kaputt, wie bisher); scheitert ein spaeterer Regenerate-Versuch, wird das
  bisher beste Artefakt behalten.
"""
from dataclasses import dataclass, field
import time
from typing import Callable

from loguru import logger

_DEFAULT_CRITIQUE = "Improve the weakest dimension; be more specific and punchier."


@dataclass
class Judgment:
    """Urteil des Checkers ueber ein Artefakt.

    score    — 0-100 Gesamtbewertung.
    critique — kurzer, konkreter Fix-Hinweis fuer den naechsten Maker-Lauf.
    dims     — optionale Per-Dimensions-Scores (nur fuer den Run-Log/Debug).
    ok       — False = der Checker selbst ist gescheitert (fail-soft: akzeptieren).
    """
    score: float
    critique: str = ""
    dims: dict = field(default_factory=dict)
    ok: bool = True


@dataclass
class RunLog:
    """Beobachtbarkeits-Protokoll eines refine-Laufs (-> VideoItem.loop_log_json)."""
    stage: str
    attempts: list = field(default_factory=list)   # [{iter, score, critique, dims, ms}]
    best_iter: int = 0
    best_score: float = 0.0
    passed: bool = False
    iters: int = 0

    def to_dict(self) -> dict:
        return {
            "stage": self.stage,
            "iters": self.iters,
            "best_iter": self.best_iter,
            "best_score": round(self.best_score, 1),
            "passed": self.passed,
            "attempts": self.attempts,
        }


def refine(make: Callable, check: Callable, *, stage: str,
           bar: float = 72.0, max_iters: int = 2, min_iters: int = 1):
    """Maker/Checker-Schleife mit Budget.

    make(critique: str | None) -> artifact      (critique=None beim ersten Lauf)
    check(artifact)            -> Judgment

    Gibt (best_artifact, RunLog) zurueck. `max_iters` = maximale Maker-Aufrufe.
    """
    log = RunLog(stage=stage)
    best = None
    best_score = -1.0
    critique = None
    max_iters = max(1, int(max_iters))
    min_iters = max(1, min(int(min_iters), max_iters))

    for i in range(1, max_iters + 1):
        t0 = time.monotonic()
        try:
            artifact = make(critique)
        except Exception as e:  # noqa: BLE001
            if best is None:
                raise                      # erster Versuch kaputt -> Stufe scheitert (wie bisher)
            logger.warning(f"refine[{stage}] regen attempt {i} failed, keeping best: {e}")
            break
        j = _run_check(check, artifact, stage)
        ms = int((time.monotonic() - t0) * 1000)
        log.iters = i
        log.attempts.append({"iter": i, "score": round(j.score, 1),
                             "critique": (j.critique or "")[:160],
                             "dims": j.dims, "ms": ms})
        if j.score > best_score:
            best, best_score, log.best_iter = artifact, j.score, i
        if not j.ok:
            break                          # Checker kaputt -> fail-soft akzeptieren
        if j.score >= bar and i >= min_iters:
            log.passed = True
            break
        critique = j.critique or _DEFAULT_CRITIQUE

    log.best_score = best_score if best_score >= 0 else 0.0
    return best, log


def _run_check(check: Callable, artifact, stage: str) -> Judgment:
    """Checker fail-soft ausfuehren: jeder Fehler -> Judgment(ok=False) statt Crash."""
    try:
        j = check(artifact)
        if isinstance(j, Judgment):
            return j
        logger.warning(f"refine[{stage}] check returned non-Judgment, accepting")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"refine[{stage}] check failed (fail-soft accept): {e}")
    return Judgment(score=0.0, ok=False)

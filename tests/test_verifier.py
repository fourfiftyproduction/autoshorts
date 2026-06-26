"""Tests fuer das Maker/Checker-Refine-Primitive (Loop-Engine-Kern)."""
import pytest

from backend.loop.verifier import Judgment, refine


def _checker(scores):
    """Checker, der pro Aufruf den naechsten Score aus `scores` liefert."""
    it = iter(scores)

    def check(artifact):
        return Judgment(score=next(it), critique="fix the hook")
    return check


def test_accepts_first_when_above_bar():
    calls = []

    def make(critique):
        calls.append(critique)
        return "draft-1"
    best, log = refine(make, _checker([90]), stage="s", bar=72, max_iters=3)
    assert best == "draft-1"
    assert calls == [None]            # nur ein Maker-Aufruf
    assert log.passed and log.best_score == 90 and log.iters == 1


def test_regenerates_with_critique_until_bar():
    seen = []

    def make(critique):
        seen.append(critique)
        return f"draft-{len(seen)}"
    best, log = refine(make, _checker([50, 80]), stage="s", bar=72, max_iters=3)
    assert best == "draft-2"
    assert seen == [None, "fix the hook"]   # zweiter Lauf bekam die Kritik
    assert log.passed and log.best_iter == 2 and log.iters == 2


def test_keeps_best_when_budget_exhausted():
    def make(critique):
        return object()
    # nie ueber der Latte; bestes (hoechstes) Artefakt = das mit score 65
    best, log = refine(make, _checker([60, 65, 40]), stage="s", bar=90, max_iters=3)
    assert not log.passed
    assert log.best_iter == 2 and log.best_score == 65 and log.iters == 3


def test_budget_caps_maker_calls():
    n = {"c": 0}

    def make(critique):
        n["c"] += 1
        return "x"
    refine(make, _checker([10, 10, 10, 10, 10]), stage="s", bar=99, max_iters=2)
    assert n["c"] == 2                # max_iters deckelt harte Obergrenze


def test_broken_checker_failsoft_accepts_first():
    def make(critique):
        return "draft"

    def check(artifact):
        raise RuntimeError("judge LLM 500")
    best, log = refine(make, check, stage="s", bar=72, max_iters=3)
    assert best == "draft"           # akzeptiert trotz kaputtem Judge
    assert not log.passed and log.iters == 1


def test_first_maker_failure_raises():
    def make(critique):
        raise RuntimeError("LLM totally down")
    with pytest.raises(RuntimeError):
        refine(make, _checker([90]), stage="s", bar=72, max_iters=3)


def test_later_maker_failure_keeps_best():
    state = {"i": 0}

    def make(critique):
        state["i"] += 1
        if state["i"] == 2:
            raise RuntimeError("regen failed")
        return "draft-1"
    best, log = refine(make, _checker([50, 99]), stage="s", bar=72, max_iters=3)
    assert best == "draft-1"         # erster Lauf bleibt erhalten
    assert log.best_iter == 1


def test_min_iters_forces_second_look():
    seen = []

    def make(critique):
        seen.append(critique)
        return "x"
    # score 95 ueber bar, aber min_iters=2 erzwingt einen zweiten Lauf
    best, log = refine(make, _checker([95, 80]), stage="s", bar=72,
                       max_iters=3, min_iters=2)
    assert len(seen) == 2

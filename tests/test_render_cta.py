"""CTA-Schluss-Szene: mit `cta_generative` muss die LETZTE Szene generativ-first
geroutet werden (frische Vista), sonst zeigt z.B. der Universe-Kanal vor dem Outro
immer denselben recycelten NASA-'nebula'-Treffer. Ohne Flag bleibt das Alt-Routing."""
from backend.pipeline import render
from backend.pipeline.assets import GENERATIVE_SOURCES

_PRIORITY = ["nasa", "alibaba_image", "cloudflare", "pollinations", "pexels", "coverr"]
_SCENES = [
    {"shot": "planet saturn rings", "source": "stock", "query": "saturn"},
    {"shot": "a sweeping nebula vista", "source": "stock", "query": "nebula"},  # CTA
]


def _capture(monkeypatch):
    calls = []
    monkeypatch.setattr(
        render, "fetch_clip",
        lambda shot, out_dir, seconds, prio, style="", query=None:
            (calls.append((shot, list(prio))) or "clip.mp4"))
    return calls


def test_cta_scene_generative_first_when_flagged(monkeypatch):
    calls = _capture(monkeypatch)
    render._fetch_assets(_SCENES, "/tmp", _PRIORITY, cta_generative=True)
    cta_prio = calls[-1][1]
    assert cta_prio[0] in GENERATIVE_SOURCES   # generativ zuerst
    assert cta_prio[0] != "nasa"               # nicht mehr der recycelte NASA-Treffer


def test_non_cta_scene_unaffected_by_flag(monkeypatch):
    # erste Szene (kein CTA) behaelt stock-Routing: NASA zuerst
    calls = _capture(monkeypatch)
    render._fetch_assets(_SCENES, "/tmp", _PRIORITY, cta_generative=True)
    assert calls[0][1][0] == "nasa"


def test_cta_unchanged_without_flag(monkeypatch):
    # Default (nature-Kanaele): CTA bleibt stock-Routing -> NASA zuerst, kein Regress
    calls = _capture(monkeypatch)
    render._fetch_assets(_SCENES, "/tmp", _PRIORITY, cta_generative=False)
    assert calls[-1][1][0] == "nasa"

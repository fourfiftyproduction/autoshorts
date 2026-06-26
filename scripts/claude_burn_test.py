#!/usr/bin/env python3
"""Claude-CLI Token-Burn-Harness — misst den ECHTEN Tages-Verbrauch der Pipeline
ueber claude_cli (Max-Abo), BEVOR wir den VPS auf claude-only umstellen.

Feuert die echten Pipeline-Prompts (research-query, research-synth, ideas,
virality, script, publishmeta, optional ingest) in realistischer Tages-Menge
gegen `claude -p --output-format json` — mit denselben Flags wie der Prod-Router
(backend/llm.py:_claude_cli) plus `--output-format json`, um pro Call die echten
Input/Output-Tokens, das Kosten-Aequivalent und die Latenz auszulesen.

Aendert NICHTS an der Prod-Config (kein Settings-/Service-Touch). Reine Messung.
Die Prompt-Templates werden zur Laufzeit aus dem Code importiert -> immer faithful.

    # heutiger Real-Load (~60 LLM-Calls/Tag entspricht grob 12 Videos):
    PYTHONPATH=. .venv/bin/python scripts/claude_burn_test.py --videos 12

    # nur ein Video (schneller Smoke), worst-case ingest mitmessen, JSON dumpen:
    PYTHONPATH=. .venv/bin/python scripts/claude_burn_test.py --videos 1 \
        --include-ingest --json /tmp/burn.json

Exit 0 = kein Limit getroffen (claude-only fuer dieses Volumen tragbar).
Exit 2 = Auth fehlt (erst `claude` einloggen).  Exit 3 = Rate/Usage-Limit getroffen.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time

# --- Prompt-Templates aus dem echten Pipeline-Code (faithful, bleibt in-sync) ---
from backend.pipeline.ideas import PROMPT as IDEAS_PROMPT
from backend.pipeline.ingest import PROMPT as INGEST_PROMPT
from backend.pipeline.publishmeta import PROMPT as META_PROMPT
from backend.pipeline.research import QUERY_PROMPT, SYNTH_PROMPT
from backend.pipeline.script import PROMPT as SCRIPT_PROMPT, _DEFAULT_VISUAL_GUIDE
from backend.pipeline.virality import PROMPT as VIRALITY_PROMPT

# Exakt der System-Prompt + die Flags aus backend/llm.py:_claude_cli (Token-Profil
# muss dem Prod-Pfad entsprechen).
_SYS = ("You are a raw text-completion API. Output EXACTLY what the prompt "
        "requests — JSON only when JSON is requested. Never add commentary, "
        "questions, or approval requests.")
_DEFAULT_MODEL = "claude-haiku-4-5-20251001"
_TIMEOUT_S = 180
_LIMIT_HINTS = ("usage limit", "rate limit", "limit reached", "quota",
                "too many requests", "overloaded", "resets at", "upgrade")
_AUTH_HINTS = ("not logged in", "please log in", "/login", "authenticate",
               "invalid api key", "no credentials", "unauthorized")


def _claude_exe() -> str:
    return shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")


# --- realistische Fueller (Groessen wie im Prod-Lauf) ---------------------------
_HEADLINES = "\n".join(f"- {h}" for h in [
    "Astronomers spot a black hole that shouldn't exist this early in the universe",
    "New telescope image reveals a galaxy spinning faster than thought possible",
    "A pistol shrimp's claw snaps so fast it briefly hits sun-surface temperatures",
    "Webb detects water vapor around a rocky world 40 light-years away",
    "Why the Moon is slowly drifting away from Earth every single year",
    "Physicists measure the shortest time interval ever recorded",
    "A rogue planet wanders the galaxy with no star to orbit",
    "The Sun could fit 1.3 million Earths inside it — here's what that means",
    "Scientists find the coldest place in the known universe",
    "Neutron star collision created gold heavier than the planet",
    "How long a day on Venus really lasts will break your brain",
    "The largest structure in the universe stretches ten billion light-years",
    "A star caught being shredded by a supermassive black hole",
    "Light from this galaxy left before Earth existed",
    "The edge of the observable universe is farther than its age in light-years",
])
_RESEARCH = ("PLATFORM RESEARCH (what is winning in this niche RIGHT NOW — imitate "
             "the patterns, never copy titles):\n"
             "Algorithm reward signal: short, awe-driven scale comparisons with one "
             "concrete number land best; fast cuts, no intro.\n"
             "Overperforming angles: sun-vs-Earth scale | how fast is light really | "
             "things bigger than you can imagine | the coldest/hottest place\n"
             "Winning title formulas: This X is so Y that Z | You won't believe how "
             "X | The truth about X | X is bigger than you think\n"
             "Proven hooks: 'Most people have no idea that...' | 'This is the...' | "
             "'Imagine something so...' \n"
             "Ride these hashtags: #space #cosmos #universe #astronomy #shorts "
             "#science #didyouknow #mindblown\n"
             "Reference winners: \"How big is the universe really\" (4,200,000 views)")
_BRAND = ("Brand: fourfifty — awe-first cosmic shorts. Voice: calm, vivid, "
          "screenshot-worthy. Always one concrete number. End on the brand outro.")
_AVOID = ("\nAlready covered (do NOT repeat these topics or near-duplicates):\n"
          "- the scale of the observable universe\n- how hot the sun's core is\n"
          "- why black holes are dark\n- the speed of light explained\n")
_TOPIC = "A shrimp that punches with the heat of the sun's surface"
_SCRIPT = ("There's a shrimp that punches so hard it boils water. The pistol shrimp "
           "snaps its claw shut at a hundred kilometers an hour. That snap rips a "
           "bubble open, and when the bubble collapses it flashes hotter than the "
           "sun's surface. The flash lasts a fraction of a second, but it stuns prey "
           "instantly. A creature the size of your finger carries one of the fastest "
           "weapons on Earth. Follow for one mind-bender every day.")
_LISTING = "\n".join(f"{i}. {t}" for i, t in enumerate([
    _TOPIC, "Why a day on Venus is longer than its year",
    "The coldest place in the universe is man-made",
    "A rogue planet drifting through the galaxy alone",
    "Gold on Earth was forged in a neutron-star crash"]))
_YT_BLOCK = "\n".join(f'- "{t}" — {v:,} views' for t, v in [
    ("How big is the universe really", 4_200_000), ("The fastest thing alive", 2_800_000),
    ("This sound can kill", 1_900_000), ("Hotter than the sun", 1_500_000)])
_TT_BLOCK = ", ".join(f"#{t}" for t in
                      ["space", "cosmos", "didyouknow", "science", "fyp", "mindblown"])
_IG_BLOCK = "\n".join(f"- {s}" for s in [
    "Mind-blowing fact about deep space that sounds fake but is true",
    "The scale of the universe will make your head spin today"])
_INGEST = ((  # ~5k Zeichen Artikel-Body = worst-case Input fuer ingest
    "The pistol shrimp, also known as the snapping shrimp, is a small crustacean "
    "famous for one of the most extraordinary weapons in the animal kingdom. When it "
    "snaps its oversized claw shut, it does so with such velocity that it creates a "
    "cavitation bubble in the surrounding water. As this bubble collapses, it produces "
    "a burst of light and a temperature spike that briefly approaches that of the "
    "surface of the sun, an effect scientists call sonoluminescence. ")
    * 18)[:5000]

_FILL = dict(
    today=time.strftime("%Y-%m-%d"), niche="space and the cosmos", count=3,
    headlines=_HEADLINES, brand=f"\n{_BRAND}\n", research=f"\n{_RESEARCH}\n",
    avoid=_AVOID, yt_block=_YT_BLOCK, tt_block=_TT_BLOCK, ig_block=_IG_BLOCK,
    ideas=_LISTING, topic=_TOPIC, hook_hint="curiosity_gap",
    freshness="\n(no extra freshness block)\n", visual_guide=_DEFAULT_VISUAL_GUIDE,
    format_line="", content=_INGEST, script=_SCRIPT[:500],
)

SHARED = [("research_query", QUERY_PROMPT), ("research_synth", SYNTH_PROMPT),
          ("ideas", IDEAS_PROMPT), ("virality", VIRALITY_PROMPT)]
PER_VIDEO = [("script", SCRIPT_PROMPT), ("publishmeta", META_PROMPT)]


def _render(tmpl: str) -> str:
    return tmpl.format(**_FILL)


def _fire(exe: str, model: str, prompt: str) -> dict:
    """Ein claude-Call mit Prod-Flags + JSON-Output. Gibt Mess-Dict zurueck."""
    t0 = time.time()
    try:
        p = subprocess.run(
            [exe, "-p", "--model", model, "--setting-sources", "",
             "--system-prompt", _SYS, "--output-format", "json"],
            input=prompt, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"ok": False, "limit": False, "auth": False, "dur": _TIMEOUT_S,
                "err": f"timeout>{_TIMEOUT_S}s", "in": 0, "out": 0, "cost": 0.0}
    dur = time.time() - t0
    out = (p.stdout or "").strip()
    obj = {}
    if out:
        try:
            obj = json.loads(out)
        except json.JSONDecodeError:
            obj = {}
    blob = (out + " " + (p.stderr or "")).lower()
    is_err = bool(obj.get("is_error")) or p.returncode != 0
    auth = any(h in blob for h in _AUTH_HINTS)
    limit = any(h in blob for h in _LIMIT_HINTS)
    u = obj.get("usage") or {}
    return {
        "ok": not is_err, "limit": limit and is_err, "auth": auth and is_err,
        "dur": dur,
        "in": int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))
              + int(u.get("cache_creation_input_tokens", 0)),
        "out": int(u.get("output_tokens", 0)),
        "cost": float(obj.get("total_cost_usd") or 0.0),
        "err": "" if not is_err else (obj.get("result") or p.stderr or "error")[:200],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--videos", type=int, default=12,
                    help="Videos pro Tag zu simulieren (default 12 ~ heutiger Real-Load)")
    ap.add_argument("--model", default=_DEFAULT_MODEL)
    ap.add_argument("--include-ingest", action="store_true",
                    help="ingest-Call (worst-case ~5k-Input) pro Video mitmessen")
    ap.add_argument("--json", dest="json_out", default="",
                    help="Mess-Rohdaten als JSON hierhin schreiben")
    ap.add_argument("--dry-run", action="store_true",
                    help="Prompts nur rendern + Groessen zeigen, KEINE claude-Calls")
    a = ap.parse_args()

    per_video = PER_VIDEO + ([("ingest", INGEST_PROMPT)] if a.include_ingest else [])
    plan = list(SHARED) + [(stage, t) for _ in range(a.videos) for stage, t in per_video]

    if a.dry_run:
        print("DRY-RUN — rendert alle Prompt-Typen, ruft claude NICHT auf.\n")
        seen = {}
        for stage, tmpl in SHARED + per_video:
            if stage in seen:
                continue
            txt = _render(tmpl)
            seen[stage] = len(txt)
            print(f"  {stage:<15} chars={len(txt):>5}  ~tok={len(txt) // 4:>5}")
        print(f"\nPlan waere {len(plan)} Calls bei --videos {a.videos}. "
              "Templates importiert + gerendert OK.")
        return 0

    exe = _claude_exe()
    if not os.path.exists(exe):
        print(f"FEHLER: claude nicht gefunden ({exe}). Erst installieren/einloggen.")
        return 2
    print(f"claude={exe}  model={a.model}")
    print(f"Plan: {len(SHARED)} shared + {a.videos} videos x {len(per_video)} = "
          f"{len(plan)} Calls (back-to-back, misst auch das 5h-Fenster)\n")

    rows, by_stage = [], {}
    for i, (stage, tmpl) in enumerate(plan, 1):
        prompt = _render(tmpl)
        r = _fire(exe, a.model, prompt)
        r["stage"] = stage
        rows.append(r)
        by_stage.setdefault(stage, []).append(r)
        tag = "OK " if r["ok"] else ("AUTH" if r["auth"] else
                                     ("LIMIT" if r["limit"] else "ERR"))
        print(f"  [{i:>3}/{len(plan)}] {stage:<15} {tag:<5} "
              f"in={r['in']:>5} out={r['out']:>5} {r['dur']:>5.1f}s "
              f"${r['cost']:.4f}" + (f"  {r['err']}" if not r['ok'] else ""))
        if r["auth"]:
            print("\n>>> ABBRUCH: claude ist nicht eingeloggt. Auf dem VPS:\n"
                  "    export PATH=\"$HOME/.local/bin:$PATH\" && claude   (login, dann /exit)")
            return 2
        if r["limit"]:
            print(f"\n>>> RATE/USAGE-LIMIT nach {i} Calls getroffen -> claude-only ist "
                  "bei diesem Volumen NICHT sicher (oder Fenster war schon warm).")
            _summary(rows, by_stage, a, hit=i)
            _dump(a.json_out, rows)
            return 3

    _summary(rows, by_stage, a, hit=0)
    _dump(a.json_out, rows)
    return 0


def _summary(rows, by_stage, a, hit: int) -> None:
    ok = [r for r in rows if r["ok"]]
    tin = sum(r["in"] for r in ok)
    tout = sum(r["out"] for r in ok)
    tcost = sum(r["cost"] for r in ok)
    twall = sum(r["dur"] for r in rows)
    print("\n" + "=" * 64)
    print(f"GEMESSEN: {len(ok)}/{len(rows)} ok | in={tin:,} out={tout:,} "
          f"(total {tin + tout:,} tok) | ${tcost:.4f}-Aequiv | wall {twall:.0f}s")
    print("\nPer Stage (avg in/out tok, avg s):")
    for stage, rs in by_stage.items():
        o = [r for r in rs if r["ok"]] or rs
        print(f"  {stage:<15} n={len(rs):<3} "
              f"in~{statistics.mean(r['in'] for r in o):>6.0f} "
              f"out~{statistics.mean(r['out'] for r in o):>6.0f} "
              f"{statistics.mean(r['dur'] for r in o):>5.1f}s")

    if ok:
        avg_tok = (tin + tout) / len(ok)
        avg_cost = tcost / len(ok)
        print(f"\nHochrechnung (avg {avg_tok:,.0f} tok / ${avg_cost:.4f} pro Call):")
        print(f"  {'Calls/Tag':>10} {'Tok/Tag':>12} {'Tok/Woche':>13} {'$-Aequiv/Wo':>13}")
        for daily in sorted({len(rows), 30, 60, 120}):
            wk = avg_tok * daily * 7
            print(f"  {daily:>10} {avg_tok * daily:>12,.0f} {wk:>13,.0f} "
                  f"{avg_cost * daily * 7:>13.2f}")
        print("\n  (Real-Load aktuell ~60 Calls/Tag laut journalctl. Max-Limits sind "
              "5h-rollierend + woechentlich; ueber den Tag verteilt = mehr Luft als "
              "dieser Back-to-Back-Burst.)")
    if hit == 0:
        print(f"\nVERDIKT: {len(rows)} Calls back-to-back OHNE Limit-Treffer. "
              "claude-only fuer dieses Volumen tragbar. Empfehlung: llm_order="
              "[\"claude_cli\",\"openrouter\"] (claude primary, openrouter als Tail-"
              "Fallback) statt reinem claude-only — kostenlose Ausfallsicherung.")
    print("=" * 64)


def _dump(path: str, rows) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2)
        print(f"\nRohdaten -> {path}")


if __name__ == "__main__":
    sys.exit(main())

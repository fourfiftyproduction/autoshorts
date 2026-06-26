"""Loop-Engineering-Layer (AutoShorts V4).

Macht aus der linearen Pipeline eine selbst-verbessernde Schleife:
- `verifier`  — generisches Maker/Checker-Refine-Primitive (erzeuge → bewerte →
  regenerate mit Budget), das eine Kreativ-Stufe in eine Qualitaets-Schleife verwandelt.
- `state`     — per-Kanal Lern-Gedaechtnis (STATE-Rueckgrat): destillierte Lehren aus
  der eigenen Performance, injiziert in die Generierungs-Prompts.
- `analyst`   — aeussere Schleife: liest die eigene YouTube-Analytics und schreibt
  Lehren ins STATE zurueck.

Alles ist per Setting opt-in (Defaults konservativ aus) und fail-soft: scheitert ein
Judge/Analyst, faellt die Pipeline auf das bisherige lineare Verhalten zurueck.
"""

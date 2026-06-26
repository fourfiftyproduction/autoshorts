"""publishAt-Zeitberechnung.
- Ohne `slots`: Phase-A-Verhalten (now + Lead) — Default, von Alt-Tests genutzt.
- Mit `slots`: festes Tagesraster (Stunden in TZ `tz`), nächster freier Slot
  > now+Lead, der nicht schon belegt ist (`scheduled` = vorhandene publishAt, UTC).
Slots/TZ/Belegung liefert der Aufrufer (approval.py liest sie aus den Settings)."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

DEFAULT_SLOTS = [12, 17, 20]          # US-Eastern-Primetime für Shorts
DEFAULT_TZ = "America/New_York"


def _floor_min(dt: datetime) -> datetime:
    """Auf UTC-Minute normalisieren (robuster Belegungs-Vergleich).
    Naive datetimes (z.B. aus SQLite) werden als UTC interpretiert."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(second=0, microsecond=0)


def next_publish_at(now: datetime, lead_minutes: int = 20, slots=None,
                    tz: str | None = None, scheduled=()) -> datetime:
    """tz-aware UTC-Zeitpunkt für YouTube `publishAt` (muss > jetzt sein).

    `slots=None` -> einfacher Lead (now + lead_minutes).
    `slots=[12,17,20]` -> nächster freier Tages-Slot in TZ `tz`, der streng
    > now+lead liegt und nicht in `scheduled` (belegte publishAt) fällt; rollt
    bis zu 7 Tage vorwärts."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    earliest = now + timedelta(minutes=lead_minutes)
    if slots is None:
        return earliest.astimezone(timezone.utc)

    zone = ZoneInfo(tz or DEFAULT_TZ)
    hours = sorted(slots)
    taken = {_floor_min(s) for s in scheduled}
    day = earliest.astimezone(zone).date()
    for _ in range(8):                       # heute + bis zu 7 Folgetage
        for h in hours:
            cand_local = datetime.combine(day, time(h), tzinfo=zone)
            cand_utc = cand_local.astimezone(timezone.utc)
            if cand_utc <= earliest:
                continue
            if _floor_min(cand_utc) in taken:
                continue
            return cand_utc
        day = day + timedelta(days=1)
    return earliest.astimezone(timezone.utc)  # Fallback (praktisch unerreichbar)

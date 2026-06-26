from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from backend.control.slots import next_publish_at

ET = ZoneInfo("America/New_York")
SLOTS = [12, 17, 20]


def test_next_publish_at_adds_lead_in_utc():
    now = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
    pa = next_publish_at(now, lead_minutes=20)
    assert pa == now + timedelta(minutes=20)
    assert pa.tzinfo is not None


def test_naive_now_is_treated_as_utc():
    naive = datetime(2026, 6, 15, 12, 0)
    pa = next_publish_at(naive, lead_minutes=15)
    assert pa.tzinfo == timezone.utc
    assert pa.hour == 12 and pa.minute == 15


def _et(y, m, d, h):
    return datetime(y, m, d, h, tzinfo=ET).astimezone(timezone.utc)


def test_grid_picks_next_et_slot_same_day():
    # 09:00 ET -> nächster Slot heute 12:00 ET (DST: EDT = UTC-4)
    now = datetime(2026, 6, 15, 9, 0, tzinfo=ET).astimezone(timezone.utc)
    pa = next_publish_at(now, slots=SLOTS, tz="America/New_York")
    assert pa == _et(2026, 6, 15, 12)
    assert pa.tzinfo == timezone.utc


def test_grid_rolls_to_next_day_when_all_passed():
    # 21:00 ET -> alle Slots durch -> morgen 12:00 ET
    now = datetime(2026, 6, 15, 21, 0, tzinfo=ET).astimezone(timezone.utc)
    pa = next_publish_at(now, slots=SLOTS, tz="America/New_York")
    assert pa == _et(2026, 6, 16, 12)


def test_grid_skips_taken_slots():
    now = datetime(2026, 6, 15, 9, 0, tzinfo=ET).astimezone(timezone.utc)
    scheduled = [_et(2026, 6, 15, 12), _et(2026, 6, 15, 17)]
    pa = next_publish_at(now, slots=SLOTS, tz="America/New_York", scheduled=scheduled)
    assert pa == _et(2026, 6, 15, 20)


def test_grid_strictly_after_lead():
    # 11:50 ET + 20 min lead -> 12:10 ET liegt nach 12:00 -> 12:00 fällt weg -> 17:00
    now = datetime(2026, 6, 15, 11, 50, tzinfo=ET).astimezone(timezone.utc)
    pa = next_publish_at(now, lead_minutes=20, slots=SLOTS, tz="America/New_York")
    assert pa == _et(2026, 6, 15, 17)

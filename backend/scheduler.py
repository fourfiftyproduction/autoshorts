"""Tages-Scheduler: erzeugt einmal pro Kalendertag `daily_count` Ideen für
`daily_channel_id`, getimed auf `daily_gen_time` in `daily_tz`. Reiner asyncio-Loop
(kein zusätzlicher Dependency). Idempotenz: Lauf-Datum in `data/scheduler_state.json`."""
import asyncio
import json
from datetime import datetime, time
from zoneinfo import ZoneInfo

from loguru import logger

from backend import settings as cfg

_STATE_FILE = cfg.DATA_DIR / "scheduler_state.json"


def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_state(d: dict) -> None:
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _STATE_FILE.write_text(json.dumps(d), encoding="utf-8")


def _last_run_date() -> str | None:
    return _load_state().get("last_run_date")


def _set_last_run_date(d: str) -> None:
    st = _load_state()
    st["last_run_date"] = d
    _save_state(st)


def _parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def _due_channels(s: dict) -> list[tuple[int, int]]:
    """(channel_id, daily_count) für jeden Channel mit config.daily_enabled=True.
    Fallback (kein Channel opt-in): der globale `daily_channel_id` (Single-Channel-Betrieb,
    abwärtskompatibel). MIGRATION: für Multi-Channel auf JEDEM gewünschten Channel
    (auch dem bestehenden) `daily_enabled: true` im config_json setzen."""
    from sqlmodel import select

    from backend.db import get_session
    from backend.models import Channel
    out: list[tuple[int, int]] = []
    with get_session() as sess:
        for ch in sess.exec(select(Channel)).all():
            conf = ch.config()
            if conf.get("daily_enabled"):
                out.append((ch.id, int(conf.get("daily_count", s.get("daily_count", 3)))))
    if not out:
        out.append((int(s.get("daily_channel_id", 1)), int(s.get("daily_count", 3))))
    return out


async def _poll_youtube(s: dict) -> None:
    """YouTube-Polling im Scheduler-Takt: Reconcile + Lifetime-Stats stuendlich,
    Analytics (Retention/CTR, ~48h Lag) taeglich. Komplett fail-soft — ein
    fehlendes Token/Quota bricht weder den Poll noch den Scheduler. Per Setting
    `youtube_poll_enabled` abschaltbar (der ganze Loop haengt an AUTOSHORTS_NO_SCHEDULER)."""
    if not s.get("youtube_poll_enabled", True):
        return
    import time as _time
    from backend import youtube_sync as ys
    now = _time.time()
    st = _load_state()
    if now - float(st.get("last_reconcile_ts", 0) or 0) >= 3600:
        try:
            await asyncio.to_thread(ys.reconcile_all)
            await asyncio.to_thread(ys.collect_stats_all)
        except Exception as e:
            logger.error(f"youtube reconcile/stats poll failed: {e}")
        st = _load_state()
        st["last_reconcile_ts"] = now
        _save_state(st)
    if now - float(st.get("last_analytics_ts", 0) or 0) >= 86400:
        try:
            await asyncio.to_thread(ys.collect_analytics_all)
        except Exception as e:
            logger.error(f"youtube analytics poll failed: {e}")
        st = _load_state()
        st["last_analytics_ts"] = now
        _save_state(st)


async def _run_analyst(s: dict) -> None:
    """Aeussere Loop-Schleife im Scheduler-Takt: destilliert selten (Default woechentlich)
    Lehren aus der eigenen Analytics ins STATE (backend.loop.analyst). Komplett fail-soft +
    gebudgetet (Kadenz `loop_analyst_every_hours`, min. Videos je Kanal). Default aus."""
    if not s.get("loop_analyst_enabled"):
        return
    import time as _time
    every = max(1, int(s.get("loop_analyst_every_hours", 168) or 168)) * 3600
    now = _time.time()
    st = _load_state()
    if now - float(st.get("last_analyst_ts", 0) or 0) < every:
        return
    try:
        from backend.loop import analyst
        await asyncio.to_thread(analyst.run_all)
    except Exception as e:
        logger.error(f"analyst poll failed: {e}")
    st = _load_state()
    st["last_analyst_ts"] = now
    _save_state(st)


async def scheduler_loop():
    logger.info("daily scheduler started")
    while True:
        try:
            s = cfg.load_settings()
            await _poll_youtube(s)
            await _run_analyst(s)
            if not s.get("daily_enabled", True):
                await asyncio.sleep(60)
                continue
            zone = ZoneInfo(s.get("daily_tz", "Europe/Berlin"))
            now = datetime.now(zone)
            today = now.date().isoformat()
            due = datetime.combine(now.date(), _parse_hhmm(s.get("daily_gen_time", "08:00")),
                                   tzinfo=zone)
            if now >= due and _last_run_date() != today:
                channels = _due_channels(s)
                logger.info(f"daily run: generating for channels {channels}")
                # Datum sofort markieren -> genau ein Versuch/Tag (kein Retry-Sturm bei Fehler)
                _set_last_run_date(today)
                from backend.generation import create_ideas
                for ch_id, count in channels:
                    try:
                        ids = await asyncio.to_thread(create_ideas, ch_id, count)
                        logger.info(f"daily run done ch {ch_id}: created items {ids}")
                    except Exception as e:
                        logger.error(f"daily generation failed ch {ch_id}: {e}")
        except Exception as e:
            logger.error(f"scheduler tick crashed: {e}")
        await asyncio.sleep(60)

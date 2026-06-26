import json
from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


class State:
    IDEA = "idea"
    SCRIPTED = "scripted"
    SCRIPT_REVIEW = "script_review"
    RENDERING = "rendering"
    RENDERED = "rendered"
    VIDEO_REVIEW = "video_review"
    PUBLISH_APPROVAL = "publish_approval"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    AWAITING_APPROVAL = "awaiting_approval"
    SCHEDULED = "scheduled"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class Channel(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    niche: str = ""
    language: str = "en"
    slug: str = ""            # Ordnername unter resource/channels/ (= Asset-/Manifest-Quelle)
    voice_name: str = "en-US-BrianMultilingualNeural-Male"
    asset_priority: str = ""  # CSV-Override, leer = global
    # Pro-Channel-Profil als JSON-Blob (mirror der storyboard_json/publish_meta_json-Konvention).
    # Trägt alle Overrides, die früher global in settings.json "brand" lagen + Multi-Channel-Extras:
    # handle, tagline, audience, persona, caption_font, caption_highlight, asset_priority (Liste),
    # image_style, youtube_token_path, publish_slots, publish_tz,
    # daily_enabled, daily_count, hook_style, pacing, banned_moves, cta_rules.
    config_json: str = "{}"

    def config(self) -> dict:
        """Merged Pro-Channel-Profil: globaler `brand`-Block (Fallback) < config_json-Blob
        < gesetzte Skalar-Spalten. Leerer Blob -> verhält sich wie der bisherige Single-Channel
        (alles aus settings.json). `asset_priority` wird zu einer Liste normalisiert
        (Blob-Liste > Channel-CSV > globales settings.asset_priority)."""
        from backend import settings as cfg
        s = cfg.load_settings()
        merged = dict(s.get("brand", {}) or {})
        try:
            blob = json.loads(self.config_json or "{}")
        except (ValueError, TypeError):
            blob = {}
        merged.update({k: v for k, v in blob.items() if v not in (None, "", [])})
        for key, col in (("name", self.name), ("niche", self.niche),
                         ("language", self.language), ("voice_name", self.voice_name)):
            if col:
                merged[key] = col
        ap = blob.get("asset_priority")
        if not ap and self.asset_priority:
            ap = [x.strip() for x in self.asset_priority.split(",") if x.strip()]
        merged["asset_priority"] = ap or s.get("asset_priority", [])
        return merged


class VideoItem(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    channel_id: int = Field(foreign_key="channel.id")
    state: str = State.IDEA
    topic: str = ""
    hook_format: str = ""          # pattern_interrupt | curiosity_gap | direct_address
    virality_score: int = 0        # 0-100, LLM-Rubrik (hook/emotion/curiosity/specificity)
    virality_reason: str = ""      # kurze Begruendung des Scores
    script: str = ""
    storyboard_json: str = "[]"    # [{scene, text, shot, source}]
    music_mood: str = ""           # von script-Stage gesetzt, von render gelesen
    music_credit: str = ""         # Jamendo-Credit "Track|Artist", von publishmeta gelesen
    asset_credits: str = ""        # Pflicht-Credits genutzter Assets (JSON-Liste Strings) -> Caption
    video_path: str = ""
    publish_meta_json: str = "{}"  # {platform: {title, caption, hashtags}}
    published_json: str = "{}"     # {platform: url|error}
    loop_log_json: str = "{}"      # Loop-Engine Run-Log (Verifier-Versuche/Scores/Kritiken) je Stufe
    error_message: str = ""
    prev_state: str = ""           # fuer Retry nach failed
    discord_message_id: Optional[int] = None  # Discord-Nachricht der Freigabe (Recovery)
    publish_at: Optional[datetime] = None      # geplanter YouTube-publishAt (UTC)
    youtube_video_id: str = ""     # denormalisierte YT-Video-ID (aus published_json), von youtube_sync gesetzt
    youtube_state: str = ""        # echter YT-privacyStatus laut Reconcile: public|unlisted|private|deleted
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VideoStat(SQLModel, table=True):
    """Aktueller Lifetime-/Analytics-Stand pro Video (Upsert, 1 Zeile je Video).
    views/likes/comments aus der Data API (billig, ~real-time). Die Analytics-Felder
    (Retention/CTR/Impressions/Subs) kommen aus der Analytics-API (~48h Lag) und bleiben
    None, solange noch nicht geholt."""
    video_id: int = Field(primary_key=True, foreign_key="videoitem.id")
    youtube_video_id: str = ""
    views: int = 0
    likes: int = 0
    comments: int = 0
    avg_view_pct: Optional[float] = None          # averageViewPercentage 0-100 (Retention)
    avg_view_seconds: Optional[float] = None       # averageViewDuration (Sekunden)
    ctr: Optional[float] = None                    # impressionClickThroughRate (Prozent 0-100 laut Analytics-API)
    impressions: Optional[int] = None
    subscribers_gained: Optional[int] = None
    estimated_minutes_watched: Optional[float] = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    analytics_at: Optional[datetime] = None        # wann Analytics-Felder zuletzt geholt wurden


class VideoStatSnapshot(SQLModel, table=True):
    """Zeitreihen-Punkt fuer Trend-Charts. Pro Video max. 1 Zeile/Kalendertag (UTC),
    upsert auf den Tag -> bounded Wachstum + saubere Tagespunkte."""
    id: Optional[int] = Field(default=None, primary_key=True)
    video_id: int = Field(foreign_key="videoitem.id", index=True)
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc), index=True)
    views: int = 0
    likes: int = 0
    comments: int = 0


class ChannelMemory(SQLModel, table=True):
    """STATE-Rueckgrat der Loop-Engine: per-Kanal Lern-Gedaechtnis (1 Zeile je Kanal).
    `lessons_json` = vom analyst destillierte, geclampte Lehren (winning_hooks/topics,
    title_patterns, avoid, notes), die `loop.state.prompt_block` in die Generierungs-
    Prompts injiziert."""
    channel_id: int = Field(primary_key=True, foreign_key="channel.id")
    lessons_json: str = "{}"
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

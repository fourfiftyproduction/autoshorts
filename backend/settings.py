import copy
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # autoshorts-v2
# DATA_DIR per Env ueberschreibbar (Demo/CI/zweite Instanz), sonst Projekt-data/.
DATA_DIR = Path(os.environ["AUTOSHORTS_DATA_DIR"]) if os.environ.get("AUTOSHORTS_DATA_DIR") else ROOT / "data"
STORAGE_DIR = ROOT / "storage"
SECRETS_DIR = ROOT / "secrets"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS = {
    "gates": {"script_review": True, "video_review": True, "publish_approval": True},
    "asset_priority": ["nasa", "alibaba_image", "cloudflare", "pollinations", "pexels", "pixabay", "coverr"],
    "music_source": "jamendo",     # "jamendo" (Auto-Fetch) | "pool" (29-Song-Pool)
    "jamendo_client_id": "",       # leer -> Fallback auf Pool
    "music_license_cc": "by",      # client-seitiger Lizenz-Filter (nur reines CC-BY)
    "cloudflare_account_id": "",
    "cloudflare_api_token": "",
    "pixabay_api_key": "",         # free-license Stock-Video (Pixabay Content License)
    "coverr_api_key": "",          # free-license Stock-Video (Coverr License)
    "alibaba_api_key": "",         # Alibaba Cloud Model Studio (DashScope) -> Qwen via OpenAI-compat (backend/llm.py)
    "alibaba_base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",  # intl (Singapur); China-Endpoint: dashscope.aliyuncs.com/compatible-mode/v1
    "alibaba_model": "qwen-plus",  # qwen-plus (balance) | qwen-flash (guenstig/schnell) | qwen-max (stark)
    "alibaba_image_model": "wan2.2-t2i-flash",  # Tongyi Wanxiang Text-to-Image (Wan2.2) -> starke generative Quelle (assets.py)
    "alibaba_image_size": "720*1280",           # 9:16 portrait; flash deckelt Pixel -> Ken-Burns skaliert hoch
    "alibaba_image_base_url": "https://dashscope-intl.aliyuncs.com/api/v1",  # native DashScope async (NICHT compatible-mode)
    "groq_api_key": "",            # Groq (OpenAI-compat, schnell + grosszuegiges Gratis-Kontingent); leer -> inert
    "groq_base_url": "https://api.groq.com/openai/v1",
    "groq_model": "llama-3.3-70b-versatile",
    "platforms": {"youtube": True, "tiktok": True, "instagram": True},
    "publish_privacy": "private",  # public | unlisted | private (nur YouTube wirksam)
    "script_freshness": "auto",    # off | rss | articles (gratis) | search/auto (Grounding->articles->rss)
                                   # auto = beste verfuegbare Quelle, ohne Paid-Key automatisch nur gratis-Quellen
    "gemini_paid_api_key": "",     # Paid-Key: LLM-Bulk-Fallback (backend/llm.py)
    "gemini_model": "gemini-2.5-flash-lite",  # aktuelles guenstiges Flash-Modell (gemini-2.0-flash ist EOL seit 2026-06-01)
    "openrouter_model": "",        # VPS-LLM (Datacenter, Gemini dort geoblockt); leer -> openai_model_name aus mpt_config (gpt-4o-mini)
    "tavily_api_key": "",          # Freshness-Grounding (gratis 1000/mo) statt Paid-Gemini; leer -> articles/rss
    "jina_api_key": "",            # Jina Reader Artikel-Extraktion: leer = keyless ~20 RPM, mit Key 500 RPM
    "research_enabled": True,      # Plattform-Research (YT/TikTok/IG) fuer Ideen/Script/Meta
    "youtube_poll_enabled": True,  # Scheduler-Poll: Reconcile+Stats stuendlich, Analytics taeglich
    "llm_order": ["claude_cli", "gemini"],  # Claude-Abo primary, Paid-Gemini Fallback (backend/llm.py)
    "claude_cli_model": "claude-haiku-4-5-20251001",  # claude_cli = Claude Code CLI (Max-Abo)
    "daily_enabled": True,         # Tages-Scheduler: erzeugt taeglich Ideen (backend/scheduler.py)
    "daily_count": 3,              # wie viele Ideen pro Tag
    "daily_gen_time": "08:00",     # HH:MM in daily_tz (Previews vormittags fertig)
    "daily_tz": "Europe/Berlin",   # Zeitzone fuer daily_gen_time
    "daily_channel_id": 1,         # Channel, fuer den taeglich generiert wird
    "publish_slots": [12, 17, 20], # YouTube-publishAt-Raster (Stunden) in publish_tz
    "publish_tz": "America/New_York",  # US-Eastern-Primetime (DST-korrekt via zoneinfo)
    "popups_enabled": True,        # Keyword-Popups im Render (Emoji/Foto-Sticker, synced)
    "popups_max": 6,               # max Popups pro Video (Dichte-Cap)
    # --- Loop-Engine (AutoShorts V4): Maker/Checker-Verifier + Lern-STATE + Analyst ---
    # Alle opt-in (Default aus) -> bestehendes lineares Verhalten bleibt unveraendert,
    # bis sie im Runtime-data/settings.json (z.B. auf dem VPS) eingeschaltet werden.
    "loop_script_judge": False,      # Skript-Verifier-Schleife (script.run) an/aus
    "script_quality_bar": 72,        # Score-Latte 0-100, ab der ein Skript akzeptiert wird
    "script_max_iters": 2,           # max Maker-Aufrufe (1 = kein Regenerate -> Schleife inert)
    "loop_idea_select": False,       # Ideen ueber-generieren + die staerksten auswaehlen
    "idea_overgenerate_factor": 2.0, # erzeuge count*factor Ideen, behalte die besten count
    "idea_quality_bar": 55,          # Mindest-virality_score, um behalten zu werden
    "loop_state_inject": False,      # gelernte Lehren (STATE) in ideas/script-Prompts injizieren
    "loop_analyst_enabled": False,   # aeussere Schleife: YouTube-Analytics -> STATE-Lehren
    "loop_analyst_every_hours": 168, # Analyst-Kadenz (Default woechentlich)
    "loop_analyst_min_videos": 8,    # erst ab so vielen ausgewerteten Videos je Kanal lernen
    "judge_llm_order": [],           # eigene Provider-Reihenfolge fuer Judges/Analyst
                                     # (leer = llm_order); anderes Modell als der Maker
                                     # -> weniger "Verifier-Theater"
    "brand": {                     # Marken-Profil -> in ideas/script/meta-Prompts injiziert
        "name": "fourfifty universe",
        "handle": "@fourfiftyuniverse",
        "tagline": "The universe, one mind-bender at a time.",
        "niche": "the scale, strangeness, and beauty of the cosmos — one mind-bending space fact per short: planets, stars, black holes, deep space, cosmic time and scale, and the weirdest objects in the universe, explained simply",
        "audience": "curious minds who love space and science and crave that 'feeling small in a good way' awe — daydreamers, students, and lifelong learners who scroll for wonder",
        "persona": "a calm, awe-struck guide through the cosmos — wonder without hype, scientifically accurate but plainspoken, making the vastness of the universe feel close and personal",
        "language": "en",
        "caption_font": "Arial Black",      # ASS-Fontname fuer Captions
        "caption_highlight": "#8533B7",      # Glow-Farbe des aktiven Worts (hex RGB, Brand-Purpur)
    },
}


def load_settings() -> dict:
    s = copy.deepcopy(DEFAULT_SETTINGS)
    if SETTINGS_FILE.exists():
        loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        for k, v in loaded.items():
            if isinstance(v, dict) and isinstance(s.get(k), dict):
                s[k] = {**s[k], **v}
            else:
                s[k] = v
    return s


def save_settings(s: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")

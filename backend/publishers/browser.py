"""Persistentes Chromium-Profil pro Plattform. Erster Lauf mit headless=False
+ Login durch User, Session bleibt im Profil."""
from playwright.sync_api import sync_playwright

from backend.settings import SECRETS_DIR, STORAGE_DIR


def open_profile(platform: str, headless: bool = True):
    profile_dir = SECRETS_DIR / f"browser_{platform}"
    profile_dir.mkdir(parents=True, exist_ok=True)
    pw = sync_playwright().start()
    ctx = pw.chromium.launch_persistent_context(
        str(profile_dir), headless=headless,
        viewport={"width": 1280, "height": 900},
        args=["--disable-blink-features=AutomationControlled"])
    return pw, ctx


def save_error_screenshot(page, platform: str) -> str:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    out = STORAGE_DIR / f"publish_error_{platform}.png"
    page.screenshot(path=str(out))
    return str(out)
